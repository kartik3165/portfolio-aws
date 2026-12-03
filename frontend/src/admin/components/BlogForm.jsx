import React, { useState, useEffect, useRef, useDeferredValue } from 'react';
import MarkdownRenderer from '../../components/MarkdownRenderer';
import MarkdownToolbar from './MarkdownToolbar';
import { addBlog, updateBlog } from '../../api/blog';
import { compressImage } from '../utils/image';
import { uploadFile } from '../../api/upload';
import { slugify } from '../utils/string';

const WORDS_PER_MINUTE = 200;
const escapeRegExp = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const imageFrom = (files) => [...(files || [])].find(f => f.type.startsWith('image/'));

const Spinner = ({ className = 'h-6 w-6' }) => (
    <svg className={`animate-spin text-indigo-600 ${className}`} xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 0115.373 0H12v4.291c2.16 0 4.12.86 5.6 2.291l-1.6 1.71z"></path>
    </svg>
);

// BlogPage remounts this form for every edit, so initial state is computed once.
const toFormData = (blog) => ({
    slug: '',
    title: '',
    excerpt: '',
    author: '',
    date: new Date().toISOString().split('T')[0],
    readtime: '',
    image: '',
    gallery: [],
    tags: '',
    content: '',
    is_draft: false,
    ...(blog && {
        ...Object.fromEntries(Object.entries(blog).map(([k, v]) => [k, v ?? ''])),
        gallery: blog.gallery || [],
        tags: Array.isArray(blog.tags) ? blog.tags.join(', ') : (blog.tags || ''),
        is_draft: !!blog.is_draft,
    }),
});

const BlogForm = ({ blog, onSave, onCancel }) => {
    const draftKey = `blog-draft:${blog?.id || 'new'}`;
    const [initialJson] = useState(() => JSON.stringify(toFormData(blog)));
    const [formData, setFormData] = useState(() => JSON.parse(initialJson));
    const [savedDraft, setSavedDraft] = useState(() => {
        try {
            const raw = localStorage.getItem(draftKey);
            return raw && raw !== initialJson ? JSON.parse(raw) : null;
        } catch {
            return null;
        }
    });
    const [localSavedAt, setLocalSavedAt] = useState(null);
    const [loading, setLoading] = useState(false);
    const [uploadingField, setUploadingField] = useState(null);
    const [error, setError] = useState('');
    const [isFullscreen, setIsFullscreen] = useState(false);
    const [isDarkMode, setIsDarkMode] = useState(false);
    const [viewMode, setViewMode] = useState('split'); // 'write' | 'split' | 'preview'
    const [findOpen, setFindOpen] = useState(false);
    const [findText, setFindText] = useState('');
    const [replaceText, setReplaceText] = useState('');

    const textareaRef = useRef(null);
    const previewRef = useRef(null);
    const findInputRef = useRef(null);
    const preview = useDeferredValue(formData.content);

    const isDirty = JSON.stringify(formData) !== initialJson;
    const words = formData.content.trim().split(/\s+/).filter(Boolean).length;
    const autoReadtime = `${Math.max(1, Math.ceil(words / WORDS_PER_MINUTE))} min`;
    const findCount = findText
        ? (formData.content.match(new RegExp(escapeRegExp(findText), 'gi')) || []).length
        : 0;

    // Autosave to localStorage (debounced) so a refresh or crash doesn't lose work
    useEffect(() => {
        if (!isDirty) return;
        const t = setTimeout(() => {
            try {
                localStorage.setItem(draftKey, JSON.stringify(formData));
                setLocalSavedAt(new Date());
            } catch { /* storage full / disabled: nothing to do */ }
        }, 500);
        return () => clearTimeout(t);
    }, [formData, isDirty, draftKey]);

    // Warn before leaving the page with unsaved changes
    useEffect(() => {
        if (!isDirty) return;
        const onBeforeUnload = (e) => { e.preventDefault(); e.returnValue = ''; };
        window.addEventListener('beforeunload', onBeforeUnload);
        return () => window.removeEventListener('beforeunload', onBeforeUnload);
    }, [isDirty]);

    // Escape exits fullscreen
    useEffect(() => {
        if (!isFullscreen) return;
        const handleEscape = (e) => { if (e.key === 'Escape') setIsFullscreen(false); };
        window.addEventListener('keydown', handleEscape);
        return () => window.removeEventListener('keydown', handleEscape);
    }, [isFullscreen]);

    useEffect(() => {
        if (findOpen) findInputRef.current?.select();
    }, [findOpen]);

    const handleChange = (e) => {
        const { name, value, type, checked } = e.target;
        setFormData(prev => {
            if (name === 'slug') return { ...prev, slug: slugify(value) };
            const next = { ...prev, [name]: type === 'checkbox' ? checked : value };
            // New post: slug follows the title until edited by hand
            if (name === 'title' && !blog && prev.slug === slugify(prev.title)) next.slug = slugify(value);
            return next;
        });
    };

    const setContent = (content) => setFormData(prev => ({ ...prev, content }));

    // Wrap the selection (or placeholder) in before/after at the cursor; block snippets get their own line.
    const insert = (before, after = '', placeholder = '', block = false) => {
        const ta = textareaRef.current;
        if (!ta) return;
        const { selectionStart: start, selectionEnd: end, value } = ta;
        const lead = block && start > 0 && value[start - 1] !== '\n' ? '\n' : '';
        const selected = value.slice(start, end) || placeholder;
        setContent(value.slice(0, start) + lead + before + selected + after + value.slice(end));
        const selStart = start + lead.length + before.length;
        requestAnimationFrame(() => {
            ta.focus();
            ta.setSelectionRange(selStart, selStart + selected.length);
        });
    };

    const upload = async (file, field) => {
        setUploadingField(field);
        setError('');
        try {
            const { public_url } = await uploadFile(await compressImage(file), 'blog');
            return public_url;
        } catch (err) {
            console.error('Upload failed', err);
            setError('Image upload failed');
            return null;
        } finally {
            setUploadingField(null);
        }
    };

    const handleImageUpload = async (e, field) => {
        const file = e.target.files[0];
        e.target.value = ''; // allow re-uploading the same file
        if (!file) return;
        const url = await upload(file, field);
        if (!url) return;
        if (field === 'image') setFormData(prev => ({ ...prev, image: url }));
        else setFormData(prev => ({ ...prev, gallery: [...prev.gallery, url] }));
    };

    // Paste / drop an image into the editor: upload it and insert markdown at the cursor
    const insertImageFile = async (file) => {
        const url = await upload(file, 'inline');
        if (url) insert(`![${file.name.replace(/\.[^.]+$/, '')}](${url})`);
    };

    const handlePaste = (e) => {
        const file = imageFrom(e.clipboardData.files);
        if (!file) return;
        e.preventDefault();
        insertImageFile(file);
    };

    const handleDrop = (e) => {
        const file = imageFrom(e.dataTransfer.files);
        if (!file) return;
        e.preventDefault();
        insertImageFile(file);
    };

    // ---- find & replace (case-insensitive) ----
    const selectInEditor = (start, end) => {
        const ta = textareaRef.current;
        // blur + focus makes browsers scroll the textarea to the selection
        ta.blur();
        ta.setSelectionRange(start, end);
        ta.focus();
    };

    const findNext = () => {
        if (!findText) return false;
        const ta = textareaRef.current;
        const hay = ta.value.toLowerCase();
        const needle = findText.toLowerCase();
        let i = hay.indexOf(needle, ta.selectionEnd);
        if (i === -1) i = hay.indexOf(needle); // wrap around
        if (i === -1) return false;
        selectInEditor(i, i + findText.length);
        return true;
    };

    const replaceOne = () => {
        const ta = textareaRef.current;
        const { selectionStart: s, selectionEnd: e, value } = ta;
        if (findText && value.slice(s, e).toLowerCase() === findText.toLowerCase()) {
            const next = value.slice(0, s) + replaceText + value.slice(e);
            setContent(next);
            requestAnimationFrame(() => {
                ta.setSelectionRange(s + replaceText.length, s + replaceText.length);
                findNext();
            });
        } else {
            findNext();
        }
    };

    const replaceAll = () => {
        if (!findText) return;
        setContent(formData.content.replace(new RegExp(escapeRegExp(findText), 'gi'), () => replaceText));
    };

    const handleEditorKeyDown = (e) => {
        const mod = e.ctrlKey || e.metaKey;
        const key = e.key.toLowerCase();
        if (mod && key === 'b') { e.preventDefault(); insert('**', '**', 'bold text'); }
        else if (mod && key === 'i') { e.preventDefault(); insert('*', '*', 'italic text'); }
        else if (mod && key === 'k') { e.preventDefault(); insert('[', '](https://)', 'link text'); }
        else if (mod && key === 'f') { e.preventDefault(); setFindOpen(true); findInputRef.current?.select(); }
        else if (mod && key === 's') { e.preventDefault(); e.currentTarget.form.requestSubmit(); }
        else if (e.key === 'Tab' && !e.shiftKey && !mod) { e.preventDefault(); insert('  '); }
    };

    // Proportional editor → preview scroll sync
    const handleEditorScroll = (e) => {
        const ta = e.currentTarget;
        const pv = previewRef.current;
        if (!pv || viewMode !== 'split') return;
        const ratio = ta.scrollTop / Math.max(1, ta.scrollHeight - ta.clientHeight);
        pv.scrollTop = ratio * (pv.scrollHeight - pv.clientHeight);
    };

    const handleCancel = () => {
        if (isDirty && !window.confirm('Discard unsaved changes?')) return;
        localStorage.removeItem(draftKey);
        onCancel();
    };

    const handleSubmit = async (e) => {
        e.preventDefault();
        if (loading || uploadingField) return;
        setLoading(true);
        setError('');

        const { title, slug, excerpt, author, date, image, gallery, content, is_draft } = formData;
        const payload = {
            title, slug, excerpt, author, date, image, gallery, content, is_draft,
            readtime: formData.readtime || autoReadtime,
            tags: formData.tags.split(',').map(t => t.trim()).filter(Boolean),
        };

        try {
            if (blog) await updateBlog(blog.id, payload);
            else await addBlog(payload);
            localStorage.removeItem(draftKey);
            onSave();
        } catch (err) {
            console.error('Save failed', err);
            setError('Failed to save blog post');
        } finally {
            setLoading(false);
        }
    };

    const dark = (d, l) => (isDarkMode ? d : l);
    const iconBtn = `p-2 rounded-lg transition-colors ${dark('bg-gray-700 text-gray-200 hover:bg-gray-600', 'bg-gray-200 text-gray-700 hover:bg-gray-300')}`;
    const smallInput = `px-2 py-1 text-sm rounded border ${dark('bg-gray-700 border-gray-600 text-gray-100', 'bg-white border-gray-300')}`;
    const smallBtn = `px-2 py-1 text-xs rounded border ${dark('border-gray-600 bg-gray-700 text-gray-100 hover:bg-gray-600', 'border-gray-300 bg-white hover:bg-gray-100')}`;

    return (
        <form onSubmit={handleSubmit} className="space-y-6">
            <div className="flex justify-between items-center mb-6">
                <h3 className="text-2xl font-bold">{blog ? 'Edit Blog Post' : 'Create New Blog Post'}</h3>
                <div className="flex items-center gap-4">
                    <label className="flex items-center space-x-2 mr-4 cursor-pointer">
                        <input
                            type="checkbox"
                            name="is_draft"
                            checked={formData.is_draft}
                            onChange={handleChange}
                            className="w-4 h-4 text-indigo-600 rounded focus:ring-indigo-500"
                        />
                        <span className="text-sm font-medium text-gray-700">Draft</span>
                    </label>
                    <button type="button" onClick={handleCancel} className="mr-4 text-gray-600 hover:text-gray-800">Cancel</button>
                    <button type="submit" disabled={loading || !!uploadingField} className="neo-button-primary disabled:opacity-50">
                        {loading ? 'Saving...' : 'Save Post'}
                    </button>
                </div>
            </div>

            {savedDraft && (
                <div className="p-3 bg-yellow-50 text-yellow-800 rounded border border-yellow-200 flex items-center justify-between gap-4">
                    <span>Unsaved local changes from a previous session were found.</span>
                    <div className="flex gap-2">
                        <button type="button" className="neo-button-primary text-sm" onClick={() => { setFormData(savedDraft); setSavedDraft(null); }}>Restore</button>
                        <button type="button" className="text-sm underline" onClick={() => { localStorage.removeItem(draftKey); setSavedDraft(null); }}>Discard</button>
                    </div>
                </div>
            )}

            {error && <div className="p-3 bg-red-100 text-red-700 rounded border border-red-200">{error}</div>}

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div className="space-y-4">
                    <input className="neo-input" name="title" placeholder="Blog Title" value={formData.title} onChange={handleChange} required />
                    <input className="neo-input" name="slug" placeholder="Slug (URL Friendly)" value={formData.slug} onChange={handleChange} required />
                    <div className="grid grid-cols-2 gap-4">
                        <input className="neo-input" name="author" placeholder="Author" value={formData.author} onChange={handleChange} required />
                        <input className="neo-input" name="readtime" placeholder={`Read Time (auto: ${autoReadtime})`} value={formData.readtime} onChange={handleChange} />
                    </div>
                    <input className="neo-input" type="date" name="date" value={formData.date} onChange={handleChange} required />
                    <textarea className="neo-input h-24 resize-y" name="excerpt" placeholder="Short Excerpt" value={formData.excerpt} onChange={handleChange} required />
                    <input className="neo-input" name="tags" placeholder="Tags (comma separated)" value={formData.tags} onChange={handleChange} />
                </div>

                <div className="space-y-4">
                    {/* Main Image */}
                    <div className="neo-card bg-gray-50 relative">
                        <label className="block text-sm font-bold mb-2">Main Image</label>
                        {uploadingField === 'image' && (
                            <div className="absolute inset-0 bg-white/50 z-10 flex items-center justify-center rounded-lg backdrop-blur-sm">
                                <Spinner />
                            </div>
                        )}
                        <input type="file" accept="image/*" onChange={(e) => handleImageUpload(e, 'image')} disabled={!!uploadingField} className="block w-full text-sm text-gray-500 file:mr-4 file:py-2 file:px-4 file:rounded-full file:border-0 file:text-sm file:font-semibold file:bg-indigo-50 file:text-indigo-700 hover:file:bg-indigo-100" />
                        {formData.image && <img src={formData.image} alt="Main" className="mt-2 h-32 object-cover rounded border border-gray-300" />}
                    </div>

                    {/* Gallery */}
                    <div className="neo-card bg-gray-50 relative">
                        <label className="block text-sm font-bold mb-2">Gallery Images</label>
                        {uploadingField === 'gallery' && (
                            <div className="absolute inset-0 bg-white/50 z-10 flex items-center justify-center rounded-lg backdrop-blur-sm">
                                <div className="flex flex-col items-center">
                                    <Spinner className="h-6 w-6 mb-1" />
                                    <span className="text-xs font-bold text-indigo-600 animate-pulse">Uploading...</span>
                                </div>
                            </div>
                        )}
                        <input type="file" accept="image/*" onChange={(e) => handleImageUpload(e, 'gallery')} disabled={!!uploadingField} className="block w-full text-sm text-gray-500 file:mr-4 file:py-2 file:px-4 file:rounded-full file:border-0 file:text-sm file:font-semibold file:bg-indigo-50 file:text-indigo-700 hover:file:bg-indigo-100" />
                        <div className="mt-2 flex flex-wrap gap-2">
                            {formData.gallery.map((img, idx) => (
                                <div key={img} className="relative group">
                                    <img src={img} alt={`Gallery ${idx}`} className="h-16 w-16 object-cover rounded border border-gray-300" />
                                    <button
                                        type="button"
                                        onMouseDown={(e) => e.preventDefault()}
                                        onClick={() => insert(`![Image](${img})`)}
                                        className="absolute -top-2 -left-2 bg-blue-500 text-white rounded-full w-5 h-5 flex items-center justify-center text-xs hover:bg-blue-600 opacity-0 group-hover:opacity-100 transition-opacity"
                                        title="Insert into content at cursor"
                                    >
                                        +
                                    </button>
                                    <button type="button" onClick={() => setFormData(prev => ({ ...prev, gallery: prev.gallery.filter(g => g !== img) }))} className="absolute -top-2 -right-2 bg-red-500 text-white rounded-full w-5 h-5 flex items-center justify-center text-xs hover:bg-red-600">&times;</button>
                                </div>
                            ))}
                        </div>
                    </div>
                </div>
            </div>

            {/* Editor */}
            <div className={`${isFullscreen ? 'fixed inset-0 z-[9999] bg-white' : ''} transition-all duration-300`}>
                <div className={`flex flex-col ${isFullscreen ? 'h-screen' : ''} ${dark('bg-gray-900', '')}`}>
                    {/* Control Bar */}
                    <div className={`flex items-center justify-between px-4 py-2 border-b ${dark('border-gray-700 bg-gray-800', 'border-gray-200 bg-gray-50')}`}>
                        <span className={`text-sm font-semibold ${dark('text-gray-200', 'text-gray-700')}`}>
                            {isFullscreen ? 'Fullscreen Editor' : 'Markdown Editor'}
                        </span>
                        <div className="flex items-center gap-2">
                            {/* View mode */}
                            <div className={`flex rounded-lg overflow-hidden border ${dark('border-gray-600', 'border-gray-300')}`}>
                                {['write', 'split', 'preview'].map(mode => (
                                    <button
                                        key={mode}
                                        type="button"
                                        onClick={() => setViewMode(mode)}
                                        className={`px-3 py-1.5 text-xs font-semibold capitalize ${viewMode === mode
                                            ? 'bg-indigo-600 text-white'
                                            : dark('bg-gray-700 text-gray-200 hover:bg-gray-600', 'bg-white text-gray-700 hover:bg-gray-100')}`}
                                    >
                                        {mode}
                                    </button>
                                ))}
                            </div>
                            <button type="button" onClick={() => setFindOpen(o => !o)} className={iconBtn} title="Find & Replace (Ctrl+F)">
                                <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className="w-5 h-5">
                                    <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-5.197-5.197m0 0A7.5 7.5 0 105.196 5.196a7.5 7.5 0 0010.607 10.607z" />
                                </svg>
                            </button>
                            <button
                                type="button"
                                onClick={() => setIsDarkMode(!isDarkMode)}
                                className={`p-2 rounded-lg transition-colors ${dark('bg-gray-700 text-yellow-400 hover:bg-gray-600', 'bg-gray-200 text-gray-700 hover:bg-gray-300')}`}
                                title={isDarkMode ? 'Light Mode' : 'Dark Mode'}
                            >
                                {isDarkMode ? (
                                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className="w-5 h-5">
                                        <path strokeLinecap="round" strokeLinejoin="round" d="M12 3v2.25m6.364.386l-1.591 1.591M21 12h-2.25m-.386 6.364l-1.591-1.591M12 18.75V21m-4.773-4.227l-1.591 1.591M5.25 12H3m4.227-4.773L5.636 5.636M15.75 12a3.75 3.75 0 11-7.5 0 3.75 3.75 0 017.5 0z" />
                                    </svg>
                                ) : (
                                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className="w-5 h-5">
                                        <path strokeLinecap="round" strokeLinejoin="round" d="M21.752 15.002A9.718 9.718 0 0118 15.75c-5.385 0-9.75-4.365-9.75-9.75 0-1.33.266-2.597.748-3.752A9.753 9.753 0 003 11.25C3 16.635 7.365 21 12.75 21a9.753 9.753 0 009.002-5.998z" />
                                    </svg>
                                )}
                            </button>
                            <button
                                type="button"
                                onClick={() => setIsFullscreen(!isFullscreen)}
                                className={iconBtn}
                                title={isFullscreen ? 'Exit Fullscreen (Esc)' : 'Fullscreen'}
                            >
                                {isFullscreen ? (
                                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className="w-5 h-5">
                                        <path strokeLinecap="round" strokeLinejoin="round" d="M9 9V4.5M9 9H4.5M9 9L3.75 3.75M9 15v4.5M9 15H4.5M9 15l-5.25 5.25M15 9h4.5M15 9V4.5M15 9l5.25-5.25M15 15h4.5M15 15v4.5m0-4.5l5.25 5.25" />
                                    </svg>
                                ) : (
                                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className="w-5 h-5">
                                        <path strokeLinecap="round" strokeLinejoin="round" d="M3.75 3.75v4.5m0-4.5h4.5m-4.5 0L9 9M3.75 20.25v-4.5m0 4.5h4.5m-4.5 0L9 15M20.25 3.75h-4.5m4.5 0v4.5m0-4.5L15 9m5.25 11.25h-4.5m4.5 0v-4.5m0 4.5L15 15" />
                                    </svg>
                                )}
                            </button>
                        </div>
                    </div>

                    {/* Find & Replace */}
                    {findOpen && (
                        <div
                            className={`flex flex-wrap items-center gap-2 px-4 py-2 border-b ${dark('border-gray-700 bg-gray-800 text-gray-200', 'border-gray-200 bg-gray-50 text-gray-700')}`}
                            onKeyDown={(e) => {
                                if (e.key === 'Escape') { e.stopPropagation(); setFindOpen(false); textareaRef.current?.focus(); }
                            }}
                        >
                            <input
                                ref={findInputRef}
                                className={smallInput}
                                placeholder="Find"
                                value={findText}
                                onChange={(e) => setFindText(e.target.value)}
                                onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); findNext(); } }}
                            />
                            <input
                                className={smallInput}
                                placeholder="Replace with"
                                value={replaceText}
                                onChange={(e) => setReplaceText(e.target.value)}
                                onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); replaceOne(); } }}
                            />
                            <button type="button" className={smallBtn} onClick={findNext} disabled={!findCount}>Next</button>
                            <button type="button" className={smallBtn} onClick={replaceOne} disabled={!findCount}>Replace</button>
                            <button type="button" className={smallBtn} onClick={replaceAll} disabled={!findCount}>Replace all</button>
                            <span className="text-xs opacity-75">{findText ? `${findCount} match${findCount === 1 ? '' : 'es'}` : ''}</span>
                            <button type="button" className="ml-auto text-lg leading-none px-2" onClick={() => setFindOpen(false)} title="Close (Esc)">&times;</button>
                        </div>
                    )}

                    {/* Editor and Preview */}
                    <div className={`grid grid-cols-1 gap-6 ${viewMode === 'split' ? 'lg:grid-cols-2' : ''} ${isFullscreen ? 'flex-1 min-h-0 p-6' : 'h-[600px] pt-6'}`}>
                        <div className={`flex flex-col h-full min-h-0 relative ${viewMode === 'preview' ? 'hidden' : ''}`}>
                            <label className={`text-sm font-bold mb-2 ${dark('text-gray-200', 'text-gray-700')}`}>
                                Content (Markdown) <span className="font-normal opacity-60">— paste or drop images to upload</span>
                            </label>
                            <MarkdownToolbar onInsert={insert} isDarkMode={isDarkMode} />
                            <textarea
                                ref={textareaRef}
                                name="content"
                                value={formData.content}
                                onChange={handleChange}
                                onKeyDown={handleEditorKeyDown}
                                onScroll={handleEditorScroll}
                                onPaste={handlePaste}
                                onDrop={handleDrop}
                                onDragOver={(e) => { if (e.dataTransfer.types.includes('Files')) e.preventDefault(); }}
                                className={`flex-1 font-mono text-sm p-4 resize-none focus:ring-2 focus:ring-indigo-500 rounded-lg border ${dark(
                                    'bg-gray-800 text-gray-100 border-gray-700 placeholder-gray-500',
                                    'neo-input'
                                )}`}
                                placeholder="# Start writing your blog post here..."
                            />
                            {uploadingField === 'inline' && (
                                <div className="absolute bottom-3 right-3 flex items-center gap-2 px-3 py-1.5 rounded bg-white/90 shadow text-xs font-bold text-indigo-600">
                                    <Spinner className="h-4 w-4" /> Uploading image...
                                </div>
                            )}
                        </div>
                        {viewMode !== 'write' && (
                            <div className={`flex flex-col h-full min-h-0 rounded-lg border overflow-hidden ${dark('bg-gray-800 border-gray-700', 'bg-gray-50 border-gray-200')}`}>
                                <label className={`text-sm font-bold p-2 border-b block ${dark('bg-gray-700 border-gray-600 text-gray-200', 'bg-gray-100 border-gray-200 text-gray-700')}`}>Preview</label>
                                <div ref={previewRef} className={`flex-1 overflow-y-auto p-4 ${dark('!bg-gray-800', '!bg-gray-50')}`}>
                                    <MarkdownRenderer content={preview || '*Preview will appear here*'} />
                                </div>
                            </div>
                        )}
                    </div>

                    {/* Status Bar */}
                    <div className={`flex flex-wrap gap-x-4 gap-y-1 px-4 py-2 text-xs ${dark('text-gray-400', 'text-gray-500')}`}>
                        <span>{words} words</span>
                        <span>{formData.content.length} characters</span>
                        <span>{formData.readtime || autoReadtime} read</span>
                        <span className="ml-auto">
                            {!isDirty ? 'No changes'
                                : localSavedAt ? `Unsaved · local copy ${localSavedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`
                                    : 'Unsaved changes'}
                        </span>
                        <span className="hidden md:inline opacity-75">Ctrl+B / I / K · Ctrl+F find · Ctrl+S save</span>
                    </div>
                </div>
            </div>
        </form>
    );
};

export default BlogForm;
