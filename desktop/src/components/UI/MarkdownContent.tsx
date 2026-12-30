import { Fragment, useState, type ReactNode } from 'react';

import './UI.css';

interface MarkdownContentProps {
  content: string;
}

function renderInlineSegments(text: string): ReactNode[] {
  const parts = text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return parts.map((segment, index) => {
    if (segment.startsWith('`') && segment.endsWith('`') && segment.length >= 2) {
      return (
        <code key={index} className="ui-markdown__inline-code">
          {segment.slice(1, -1)}
        </code>
      );
    }
    if (segment.startsWith('**') && segment.endsWith('**') && segment.length >= 4) {
      return <strong key={index}>{segment.slice(2, -2)}</strong>;
    }
    return <Fragment key={index}>{segment}</Fragment>;
  });
}

function CodeBlock({ language, code }: { language: string; code: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    void navigator.clipboard
      ?.writeText(code)
      .then(() => {
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1500);
      })
      .catch(() => {});
  };

  return (
    <div className="ui-markdown__code-wrap">
      <div className="ui-markdown__code-header mono">
        <span>{language || 'text'}</span>
        <button type="button" className="ui-btn" onClick={handleCopy}>
          {copied ? 'Copied' : 'Copy Code'}
        </button>
      </div>
      <pre className="ui-markdown__pre">
        <code>{code}</code>
      </pre>
    </div>
  );
}

export function MarkdownContent({ content }: MarkdownContentProps) {
  const segments = content.split(/```([^\n]*)\n([\s\S]*?)```/g);
  const blocks: ReactNode[] = [];

  for (let i = 0; i < segments.length; i += 3) {
    const prose = segments[i];
    if (prose && prose.trim()) {
      const lines = prose.split('\n');
      let listItems: string[] = [];
      const flushList = (keySuffix: string) => {
        if (listItems.length > 0) {
          blocks.push(
            <ul key={`ul-${i}-${keySuffix}`}>
              {listItems.map((item, idx) => (
                <li key={idx}>{renderInlineSegments(item)}</li>
              ))}
            </ul>,
          );
          listItems = [];
        }
      };

      lines.forEach((rawLine, lineIdx) => {
        const line = rawLine.trimEnd();
        const trimmed = line.trim();
        if (!trimmed) {
          flushList(String(lineIdx));
          return;
        }
        if (trimmed.startsWith('### ')) {
          flushList(String(lineIdx));
          blocks.push(<h3 key={`h3-${i}-${lineIdx}`}>{renderInlineSegments(trimmed.slice(4))}</h3>);
        } else if (trimmed.startsWith('## ')) {
          flushList(String(lineIdx));
          blocks.push(<h2 key={`h2-${i}-${lineIdx}`}>{renderInlineSegments(trimmed.slice(3))}</h2>);
        } else if (trimmed.startsWith('# ')) {
          flushList(String(lineIdx));
          blocks.push(<h2 key={`h1-${i}-${lineIdx}`}>{renderInlineSegments(trimmed.slice(2))}</h2>);
        } else if (trimmed.startsWith('- ') || trimmed.startsWith('* ')) {
          listItems.push(trimmed.slice(2));
        } else if (/^\d+\.\s+/.test(trimmed)) {
          listItems.push(trimmed.replace(/^\d+\.\s+/, ''));
        } else {
          flushList(String(lineIdx));
          blocks.push(<p key={`p-${i}-${lineIdx}`}>{renderInlineSegments(trimmed)}</p>);
        }
      });
      flushList('end');
    }

    if (i + 2 < segments.length) {
      blocks.push(
        <CodeBlock
          key={`code-${i}`}
          language={(segments[i + 1] ?? '').trim()}
          code={(segments[i + 2] ?? '').replace(/\n$/, '')}
        />,
      );
    }
  }

  return <div className="ui-markdown">{blocks}</div>;
}
