import { useState } from "react";
import { HelpCircle, X } from "lucide-react";

interface NeuHintProps {
  title: string;
  steps: string[];
}

/**
 * Tactile Neumorphic '?' tooltip badge that expands an inline step-by-step hint card on click.
 */
export function NeuHint({ title, steps }: NeuHintProps) {
  const [open, setOpen] = useState(false);

  return (
    <div className="inline-block align-middle">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-label={`Подсказка: ${title}`}
        title={title}
        className={`ml-2 inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-full ${
          open ? "neu-pressed text-[#2546C8]" : "neu-btn text-[#646E80]"
        }`}
      >
        <HelpCircle className="h-3.5 w-3.5" />
      </button>

      {open && (
        <div className="neu-inset mt-3 mb-2 max-w-2xl p-4 text-left font-normal">
          <div className="mb-2 flex items-center justify-between gap-3">
            <span className="text-xs font-bold text-[#2546C8]">{title}</span>
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label="Закрыть подсказку"
              className="neu-btn flex h-6 w-6 cursor-pointer items-center justify-center rounded-full text-[#646E80]"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
          <ol className="list-decimal space-y-1.5 pl-4 text-xs leading-relaxed text-[#3B4454]">
            {steps.map((s, idx) => (
              <li key={idx}>{s}</li>
            ))}
          </ol>
        </div>
      )}
    </div>
  );
}
