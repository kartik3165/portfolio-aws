import React from 'react';
import { IMG_BASE_URL } from '../../config';

// [before, after, placeholder, block] — selection (or placeholder) goes between before/after;
// block snippets start on their own line.
const SNIPPETS = {
    h1: ['# ', '', 'Heading 1', true],
    h2: ['## ', '', 'Heading 2', true],
    h3: ['### ', '', 'Heading 3', true],
    bold: ['**', '**', 'bold text'],
    italic: ['*', '*', 'italic text'],
    strike: ['~~', '~~', 'struck text'],
    blockquote: ['> ', '', 'Quote', true],
    ul: ['- ', '', 'Item', true],
    ol: ['1. ', '', 'First step', true],
    task: ['- [ ] ', '', 'Task', true],
    link: ['[', '](https://)', 'link text'],
    image: ['![', '](https://)', 'alt text'],
    code: ['`', '`', 'code'],
    codeblock: ['```javascript\n', '\n```', '// code', true],
    codeblockLn: ['```javascript ln\n', '\n```', '// code with line numbers', true],
    mermaid: ['```mermaid\n', '\n```', 'graph TD\n    A[Start] --> B{Decision}\n    B -->|Yes| C[OK]\n    B -->|No| D[Cancel]', true],
    calloutNote: ['> [!NOTE]\n> ', '', 'Useful information that users should know.', true],
    calloutTip: ['> [!TIP]\n> ', '', 'Helpful advice for going further.', true],
    calloutWarning: ['> [!WARNING]\n> ', '', 'Something that needs urgent attention.', true],
    mathInline: ['$', '$', 'E = mc^2'],
    mathBlock: ['$$\n', '\n$$', 'E = mc^2', true],
    video: ['', '', 'https://youtu.be/YOUR_VIDEO_ID', true],
    table: ['| Header 1 | Header 2 |\n| -------- | -------- |\n| ', ' | Cell 2   |', 'Cell 1', true],
    hr: ['\n---\n', '', '', true],
    full: [`# Sample Markdown Document

## Introduction
This is a **sample Markdown file** to demonstrate basic formatting.

Markdown is:
- Easy to read
- Easy to write
- Widely supported

---

## Text Formatting
- *Italic text*
- **Bold text**
- ***Bold and italic***
- ~~Strikethrough~~

> This is a blockquote.  
> It can span multiple lines.

---

## Lists

### Unordered List
- Apples
- Bananas
  - Ripe
  - Unripe
- Oranges

### Ordered List
1. First step
2. Second step
3. Third step

---

## Links and Images
[Visit Google](https://google.com)

![Sample Image](${IMG_BASE_URL}/blog/019c0ad0-7ecb-7534-8841-001f47736a1a.webp)

---

## Code

### Inline Code
Use \`console.log()\` to print output.

### Code Block
\`\`\`python
def greet(name):
    print(f"Hello, {name}!")

greet("World")
\`\`\`

---

## Mermaid Diagram

\`\`\`mermaid
graph TD
    A[Start] --> B{Is it working?}
    B -->|Yes| C[Great!]
    B -->|No| D[Debug]
    D --> B
\`\`\`

---

## Tables

| Header 1 | Header 2 |
| -------- | -------- |
| Cell 1   | Cell 2   |
| Cell 3   | Cell 4   |
`, '', '', true],
};

const GROUPS = [
    [['H1', 'h1'], ['H2', 'h2'], ['H3', 'h3']],
    [['B', 'bold', 'Bold (Ctrl+B)'], ['I', 'italic', 'Italic (Ctrl+I)'], ['S', 'strike', 'Strikethrough'], ['Quote', 'blockquote']],
    [['List', 'ul', 'Unordered List'], ['Num', 'ol', 'Ordered List'], ['Task', 'task', 'Task List']],
    [['Link', 'link', 'Link (Ctrl+K)'], ['Img', 'image', 'Image'], ['Table', 'table']],
    [['Code', 'code', 'Inline Code'], ['{ }', 'codeblock', 'Code Block'], ['{ }+n', 'codeblockLn', 'Code Block with Line Numbers'], ['Mermaid', 'mermaid', 'Mermaid Diagram'], ['---', 'hr', 'Horizontal Rule']],
    [['Note', 'calloutNote', 'Note Callout'], ['Tip', 'calloutTip', 'Tip Callout'], ['Warn', 'calloutWarning', 'Warning Callout'], ['$x$', 'mathInline', 'Inline Math'], ['$$', 'mathBlock', 'Math Block'], ['Video', 'video', 'YouTube / Vimeo Embed']],
];

const MarkdownToolbar = ({ onInsert, isDarkMode }) => {
    const btn = isDarkMode
        ? 'border-gray-600 bg-gray-700 text-gray-100 hover:bg-gray-600'
        : 'border-gray-300 bg-gray-50 hover:bg-gray-100 active:bg-gray-200';
    const sep = isDarkMode ? 'bg-gray-600' : 'bg-gray-300';

    return (
        <div className={`flex flex-wrap gap-2 mb-2 p-2 border rounded-md ${isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-gray-50 border-gray-200'}`}>
            {GROUPS.map((group, gi) => (
                <React.Fragment key={gi}>
                    {gi > 0 && <div className={`w-px mx-1 ${sep}`}></div>}
                    {group.map(([label, key, title]) => (
                        <button
                            key={key}
                            type="button"
                            // keep textarea focus/selection when clicking
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={() => onInsert(...SNIPPETS[key])}
                            className={`px-2 py-1 text-xs font-mono border rounded transition-colors ${btn}`}
                            title={title || `Insert ${label}`}
                        >
                            {label}
                        </button>
                    ))}
                </React.Fragment>
            ))}
            <div className="flex-1"></div>
            <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => onInsert(...SNIPPETS.full)}
                className={`px-2 py-1 text-xs font-mono border rounded transition-colors ${btn}`}
                title="Insert Full Sample Document"
            >
                Full Template
            </button>
        </div>
    );
};

export default MarkdownToolbar;
