"use client";

import dynamic from "next/dynamic";
import rehypeSanitize from "rehype-sanitize";
import remarkBreaks from "remark-breaks";
import { markdownSanitizeSchema } from "@/lib/markdown";

const MDEditor = dynamic(() => import("@uiw/react-md-editor"), { ssr: false });

interface RichTextEditorProps {
  content: string;
  onChange: (md: string) => void;
  placeholder?: string;
}

export function RichTextEditor({ content, onChange, placeholder }: RichTextEditorProps) {
  return (
    <div data-color-mode="light">
      <MDEditor
        value={content}
        onChange={(val) => onChange(val || "")}
        textareaProps={{ placeholder }}
        height={250}
        preview="live"
        // The preview parses raw HTML (rehype-raw), so without the sanitizer
        // a description holding <img onerror=…> ran script in the admin.
        previewOptions={{
          remarkPlugins: [remarkBreaks],
          rehypePlugins: [[rehypeSanitize, markdownSanitizeSchema]],
        }}
      />
    </div>
  );
}
