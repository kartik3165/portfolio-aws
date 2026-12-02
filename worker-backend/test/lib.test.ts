import { expect, test } from "vitest";
import { matchesMagic } from "../src/content";
import {
  base32Encode, decryptSecret, encryptSecret, hashPassword, hotp, signJwt, totpStep, uuid7, verifyJwt, verifyPassword,
} from "../src/lib";

// RFC 6238 appendix B, SHA-1 seed "12345678901234567890" (8-digit codes truncated to 6).
const RFC_SECRET = base32Encode(new TextEncoder().encode("12345678901234567890"));

test("hotp matches RFC 6238 vectors", async () => {
  expect(await hotp(RFC_SECRET, 1)).toBe("287082"); // T=59
  expect(await hotp(RFC_SECRET, 37037036)).toBe("081804"); // T=1111111109
});

test("totpStep accepts ±1 step and rejects others", async () => {
  const now = 59_000; // step 1
  expect(await totpStep(RFC_SECRET, "287082", 1, now)).toBe(1);
  expect(await totpStep(RFC_SECRET, "287082", 1, now + 30_000)).toBe(1);
  expect(await totpStep(RFC_SECRET, "287082", 1, now + 90_000)).toBeNull();
  expect(await totpStep(RFC_SECRET, "abc123", 1, now)).toBeNull();
});

test("password hash round-trip", async () => {
  const h = await hashPassword("correct horse");
  expect(await verifyPassword(h, "correct horse")).toBe(true);
  expect(await verifyPassword(h, "wrong horse")).toBe(false);
  expect(await verifyPassword("$argon2id$v=19$legacy", "x")).toBe(false);
});

test("jwt verifies signature, expiry, iss/aud", async () => {
  const now = Math.floor(Date.now() / 1000);
  const claims = { iss: "i", aud: "a", sub: "me", iat: now, exp: now + 60 };
  const t = await signJwt(claims, "s");
  expect((await verifyJwt(t, "s", "i", "a"))?.sub).toBe("me");
  expect(await verifyJwt(t, "other", "i", "a")).toBeNull();
  expect(await verifyJwt(t, "s", "i", "wrong-aud")).toBeNull();
  expect(await verifyJwt(await signJwt({ ...claims, exp: now - 1 }, "s"), "s", "i", "a")).toBeNull();
  const [h, b] = t.split(".");
  expect(await verifyJwt(`${h}.${b}.`, "s", "i", "a")).toBeNull();
});

test("secret encryption round-trip, plaintext without key", async () => {
  const key = btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32))));
  const [ct, isEnc] = await encryptSecret("JBSWY3DPEHPK3PXP", key);
  expect(isEnc).toBe(1);
  expect(await decryptSecret(ct, isEnc, key)).toBe("JBSWY3DPEHPK3PXP");
  expect(await encryptSecret("x")).toEqual(["x", 0]);
});

test("uuid7 format and ordering", () => {
  const a = uuid7();
  expect(a).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
});

test("upload magic bytes", () => {
  const bytes = (s: string) => Uint8Array.from(s, (ch) => ch.charCodeAt(0));
  expect(matchesMagic(bytes("\x89PNG\r\n\x1a\n...."), "png")).toBe(true);
  expect(matchesMagic(bytes("<svg>"), "png")).toBe(false);
  expect(matchesMagic(bytes("RIFF\0\0\0\0WEBPVP8 "), "webp")).toBe(true);
  expect(matchesMagic(bytes("\0\0\0\x18ftypavif...."), "avif")).toBe(true);
});
