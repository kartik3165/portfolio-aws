import hashlib
import re
import secrets
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from botocore.exceptions import ClientError
from cryptography.fernet import Fernet
from pyotp import TOTP, random_base32
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import AdminCredentials

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15

# Hash verified when credentials are missing so response timing stays uniform
DUMMY_PASSWORD_HASH = PasswordHasher().hash("dummy-password-for-timing-equality")

BACKUP_CODE_LENGTH = 8
BACKUP_CODE_COUNT = 10
_BACKUP_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_TOTP_RE = re.compile(r"^\d{6}$")


class AuthRepo:
    def __init__(self, session: AsyncSession, dynamo_resource):
        self.session = session
        self.ph = PasswordHasher()
        self._login_table = dynamo_resource.Table(settings.LOGIN_ATTEMPTS_TABLE)

    @staticmethod
    def _fernet() -> Fernet | None:
        key = settings.TOTP_ENCRYPTION_KEY
        return Fernet(key.encode()) if key else None

    @classmethod
    def _encrypt_secret(cls, value: str) -> tuple[str, bool]:
        """Return (value, encrypted_flag). Encrypts TOTP material at rest."""
        fernet = cls._fernet()
        if not fernet:
            return value, False
        return fernet.encrypt(value.encode()).decode(), True

    @classmethod
    def _decrypt_secret(cls, value: str, encrypted: bool) -> str:
        fernet = cls._fernet()
        if not encrypted or not fernet:
            return value
        return fernet.decrypt(value.encode()).decode()

    @staticmethod
    def _hash_backup_code(code: str) -> str:
        return hashlib.sha256(code.encode()).hexdigest()

    @classmethod
    def generate_backup_codes(cls, count: int = BACKUP_CODE_COUNT) -> list[str]:
        return [
            "".join(secrets.choice(_BACKUP_CODE_ALPHABET) for _ in range(BACKUP_CODE_LENGTH))
            for _ in range(count)
        ]

    async def get_credentials(self) -> dict | None:
        """Retrieve stored admin credentials (decrypting TOTP material)"""
        stmt = select(AdminCredentials).where(AdminCredentials.id == 1)
        result = await self.session.execute(stmt)
        creds = result.scalar_one_or_none()
        
        if not creds:
            return None
        
        item = {
            "email": creds.email,
            "password_hash": creds.password_hash,
            "totp_secret": creds.totp_secret,
            "totp_secret_enc": creds.totp_secret_enc,
            "pending_totp_secret": creds.pending_totp_secret,
            "pending_totp_secret_enc": creds.pending_totp_secret_enc,
            "backup_codes": creds.backup_codes,
            "token_version": creds.token_version,
            "last_refresh_jti": creds.last_refresh_jti,
            "created_at": creds.created_at,
            "updated_at": creds.updated_at,
        }
        
        if item.get("totp_secret"):
            item["totp_secret"] = self._decrypt_secret(
                item["totp_secret"], item.get("totp_secret_enc", False)
            )
        if item.get("pending_totp_secret"):
            item["pending_totp_secret"] = self._decrypt_secret(
                item["pending_totp_secret"], item.get("pending_totp_secret_enc", False)
            )
        
        return item

    async def init_credentials(self, email: str, password: str) -> dict:
        """Initialize credentials from environment variables (one-time setup)"""
        normalized_email = email.lower().strip()
        password_hash = self.ph.hash(password)
        totp_secret = random_base32()
        backup_codes = self.generate_backup_codes()
        now = datetime.now().isoformat()

        totp_secret_enc, totp_enc = self._encrypt_secret(totp_secret)

        new_creds = AdminCredentials(
            id=1,
            email=normalized_email,
            password_hash=password_hash,
            totp_secret=totp_secret_enc,
            totp_secret_enc=totp_enc,
            token_version=0,
            backup_codes=str([{"hash": self._hash_backup_code(code), "used": False} for code in backup_codes]),
            created_at=now,
            updated_at=now,
        )
        
        self.session.add(new_creds)
        await self.session.flush()
        
        return {"email": normalized_email, "totp_secret": totp_secret, "backup_codes": backup_codes}

    def verify_password(self, password_hash: str, password: str) -> bool:
        """Verify a password against a stored Argon2 hash (sync, CPU-bound)"""
        try:
            self.ph.verify(password_hash, password)
            return True
        except VerifyMismatchError:
            return False

    def verify_totp(self, secret: str, code: str, valid_window: int = 1) -> bool:
        """Verify a TOTP code, tolerating +/- valid_window time steps"""
        return self.totp_step(secret, code, valid_window) is not None

    @staticmethod
    def totp_step(secret: str, code: str, valid_window: int = 1) -> int | None:
        """Return the time-step counter a valid code belongs to, or None"""
        if not secret or not code:
            return None
        totp = TOTP(secret)
        now = datetime.now()
        for offset in range(-valid_window, valid_window + 1):
            for_time = now + timedelta(seconds=offset * totp.interval)
            if totp.verify(code, for_time=for_time):
                return totp.timecode(for_time)
        return None

    async def claim_totp_step(self, step: int) -> bool:
        """Atomically record step as used; False if it (or a later one) was already used.

        Blocks replay of a TOTP code inside its validity window.
        """
        try:
            self._login_table.update_item(
                Key={"PK": "TOTP_LAST_STEP"},
                UpdateExpression="SET last_step = :s",
                ConditionExpression="attribute_not_exists(last_step) OR last_step < :s",
                ExpressionAttributeValues={":s": step},
            )
            return True
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise

    def generate_totp_secret(self) -> str:
        """Generate a new TOTP secret"""
        return random_base32()

    def provisioning_uri(self, email: str, secret: str, issuer: str = "AdminCMS") -> str:
        return TOTP(secret).provisioning_uri(name=email, issuer_name=issuer)

    async def set_pending_totp_secret(self, email: str, secret: str) -> None:
        """Store a pending TOTP secret awaiting confirmation (encrypted at rest)"""
        secret_enc, enc = self._encrypt_secret(secret)
        now = datetime.now().isoformat()
        
        stmt = update(AdminCredentials).where(AdminCredentials.id == 1).values(
            pending_totp_secret=secret_enc,
            pending_totp_secret_enc=enc,
            updated_at=now,
        )
        await self.session.execute(stmt)

    async def confirm_pending_totp_secret(self, email: str, secret: str) -> None:
        """Promote the pending TOTP secret to active (re-encrypted at rest)"""
        secret_enc, enc = self._encrypt_secret(secret)
        now = datetime.now().isoformat()
        
        stmt = update(AdminCredentials).where(AdminCredentials.id == 1).values(
            totp_secret=secret_enc,
            totp_secret_enc=enc,
            pending_totp_secret="",
            pending_totp_secret_enc=False,
            updated_at=now,
        )
        await self.session.execute(stmt)

    async def replace_backup_codes(self, email: str, codes: list[str]) -> None:
        """Replace the stored backup codes (used on regeneration)"""
        now = datetime.now().isoformat()
        backup_codes_data = [
            {"hash": self._hash_backup_code(code), "used": False}
            for code in codes
        ]
        
        stmt = update(AdminCredentials).where(AdminCredentials.id == 1).values(
            backup_codes=str(backup_codes_data),
            updated_at=now,
        )
        await self.session.execute(stmt)

    async def consume_backup_code(self, code: str) -> bool:
        """Validate and single-use consume a backup code for MFA recovery"""
        creds = await self.get_credentials()
        if not creds or not creds.get("backup_codes"):
            return False

        code_hash = self._hash_backup_code(code)
        # Parse the string representation of the list
        import ast
        try:
            codes = ast.literal_eval(creds["backup_codes"])
        except Exception:
            return False
        
        consumed = False
        for entry in codes:
            if entry.get("hash") == code_hash and not entry.get("used", False):
                entry["used"] = True
                consumed = True
                break
        if not consumed:
            return False

        now = datetime.now().isoformat()
        stmt = update(AdminCredentials).where(AdminCredentials.id == 1).values(
            backup_codes=str(codes),
            updated_at=now,
        )
        await self.session.execute(stmt)
        return True

    async def revoke_tokens(self, email: str) -> None:
        """Increment token version, invalidating all issued refresh tokens"""
        stmt = update(AdminCredentials).where(AdminCredentials.id == 1).values(
            token_version=AdminCredentials.token_version + 1,
        )
        await self.session.execute(stmt)

    async def set_last_refresh_jti(self, email: str, jti: str) -> None:
        """Persist the most recently issued refresh token id for reuse detection"""
        now = datetime.now().isoformat()
        
        stmt = update(AdminCredentials).where(AdminCredentials.id == 1).values(
            last_refresh_jti=jti,
            updated_at=now,
        )
        await self.session.execute(stmt)

    @staticmethod
    def _attempts_key(ip: str) -> dict:
        # Per-IP so a remote caller cannot lock the admin out from every network
        return {"PK": f"LOGIN_ATTEMPTS#{ip}"}

    async def is_locked_out(self, ip: str) -> bool:
        try:
            resp = self._login_table.get_item(Key=self._attempts_key(ip))
            item = resp.get("Item")
            if not item:
                return False
            locked_until = item.get("locked_until")
            if not locked_until:
                return False
            return datetime.fromisoformat(locked_until) > datetime.now()
        except ClientError:
            return False

    async def retry_after_seconds(self, ip: str) -> int:
        try:
            resp = self._login_table.get_item(Key=self._attempts_key(ip))
            item = resp.get("Item")
            if not item:
                return LOCKOUT_MINUTES * 60
            locked_until = item.get("locked_until")
            if not locked_until:
                return 0
            remaining = datetime.fromisoformat(locked_until) - datetime.now()
            return max(0, int(remaining.total_seconds()))
        except ClientError:
            return LOCKOUT_MINUTES * 60

    async def record_failed_attempt(self, ip: str) -> None:
        """Increment failure counter; lock the account after MAX_FAILED_ATTEMPTS"""
        now = datetime.now()
        # ADD creates the item on first failure. Errors propagate: falling back
        # to a fresh count of 1 would let a throttled table reset the lockout.
        resp = self._login_table.update_item(
            Key=self._attempts_key(ip),
            UpdateExpression="ADD fail_count :inc SET updated_at = :now",
            ExpressionAttributeValues={":inc": 1, ":now": now.isoformat()},
            ReturnValues="ALL_NEW",
        )
        new_fail_count = int(resp["Attributes"]["fail_count"])

        if new_fail_count >= MAX_FAILED_ATTEMPTS:
            locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            self._login_table.update_item(
                Key=self._attempts_key(ip),
                UpdateExpression="SET locked_until = :locked",
                ExpressionAttributeValues={":locked": locked_until.isoformat()},
            )

    async def clear_failed_attempts(self, ip: str) -> None:
        try:
            self._login_table.delete_item(Key=self._attempts_key(ip))
        except ClientError:
            pass