import TextEngine from "spring-text-engine";

export type HeadingTag = "h1" | "h2" | "h3" | "h4" | "h5" | "h6";

interface RiseHeadingProps {
  tag: HeadingTag;
  children: string;
  centered?: boolean;
  className?: string;
}

const RISE_LETTER_OUT = { opacity: 0, y: 24 };
const RISE_LETTER_IN = { opacity: 1, y: 0 };
const RISE_SPRING_CONFIG = { tension: 220, friction: 22 };

/**
 * Universal "Rise & Settle" heading component (h1–h6) powered strictly by spring-text-engine@0.1.5.
 * Keyed by text so switching languages (EN / PT-BR / ES / RU) cleanly springs the new heading letters into place.
 */
export function RiseHeading({
  tag,
  children,
  centered = false,
  className = "",
}: RiseHeadingProps) {
  const combinedClass = [centered ? "justify-center" : "", className]
    .filter(Boolean)
    .join(" ");

  return (
    <TextEngine
      key={`${tag}:${children}`}
      tag={tag}
      mode="once"
      overflow
      letterOut={RISE_LETTER_OUT}
      letterIn={RISE_LETTER_IN}
      letterConfig={RISE_SPRING_CONFIG}
      letterStagger={30}
      className={combinedClass}
      style={centered ? { justifyContent: "center" } : undefined}
    >
      {children}
    </TextEngine>
  );
}
