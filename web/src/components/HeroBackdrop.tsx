import { useEffect, useRef } from "react";

const REF_WIDTH = 1103;
const REF_HEIGHT = 463;

interface HeroBackdropProps {
  theme?: "light" | "dark";
}

/**
 * Responsive HiDPI Neumorphic precision dial & soft radial arc canvas.
 * Adapts cleanly to both Light Neumorphism (#E6E9EF) and Dark Neumorphism (#1E222B).
 */
export function HeroBackdrop({ theme = "light" }: HeroBackdropProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const parent = canvas.parentElement;
    if (!parent) return;

    const isDark = theme === "dark";

    const render = () => {
      const rect = parent.getBoundingClientRect();
      const width = Math.max(1, Math.floor(rect.width));
      const height = Math.max(1, Math.floor(rect.height));
      const dpr = Math.min(window.devicePixelRatio || 1, 3);

      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;

      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      // Base card interior fill
      ctx.fillStyle = isDark ? "#1D212A" : "#E8ECF3";
      ctx.fillRect(0, 0, width, height);

      const scale = Math.sqrt((width * height) / (REF_WIDTH * REF_HEIGHT));
      const clampedScale = Math.max(0.65, Math.min(1.5, scale));

      const cx = width * 0.5;
      const cy = height * 0.56;
      const arcRadius = Math.min(width * 0.42, height * 0.78);

      // Soft embossed outer ring highlight & shadow
      ctx.save();
      ctx.beginPath();
      ctx.arc(cx, cy, arcRadius, Math.PI * 1.08, Math.PI * 1.92);
      ctx.strokeStyle = isDark ? "rgba(42, 49, 64, 0.65)" : "rgba(255, 255, 255, 0.85)";
      ctx.lineWidth = 16 * clampedScale;
      ctx.lineCap = "round";
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(cx, cy, arcRadius, Math.PI * 1.08, Math.PI * 1.92);
      ctx.strokeStyle = isDark ? "rgba(8, 10, 15, 0.55)" : "rgba(163, 177, 198, 0.22)";
      ctx.lineWidth = 2 * clampedScale;
      ctx.stroke();
      ctx.restore();

      // Precision radial gauge ticks along the upper arch
      const totalTicks = 56;
      const startAngle = Math.PI * 1.1;
      const endAngle = Math.PI * 1.9;
      for (let i = 0; i <= totalTicks; i++) {
        const t = i / totalTicks;
        const angle = startAngle + t * (endAngle - startAngle);
        const isMajor = i % 7 === 0;
        const innerR = arcRadius - (isMajor ? 22 : 13) * clampedScale;
        const outerR = arcRadius - 4 * clampedScale;

        const x1 = cx + Math.cos(angle) * innerR;
        const y1 = cy + Math.sin(angle) * innerR;
        const x2 = cx + Math.cos(angle) * outerR;
        const y2 = cy + Math.sin(angle) * outerR;

        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.strokeStyle = isDark
          ? isMajor
            ? "rgba(226, 232, 240, 0.26)"
            : "rgba(148, 163, 184, 0.14)"
          : isMajor
          ? "rgba(43, 49, 59, 0.22)"
          : "rgba(115, 125, 140, 0.16)";
        ctx.lineWidth = (isMajor ? 1.8 : 1.1) * clampedScale;
        ctx.lineCap = "round";
        ctx.stroke();
      }

      // Subtle tactile dot grid across background corners
      const cell = 30 * clampedScale;
      for (let y = cell * 0.7; y < height; y += cell) {
        for (let x = cell * 0.7; x < width; x += cell) {
          const dx = (x - cx) / (width * 0.5);
          const dy = (y - cy) / (height * 0.55);
          const dist = Math.sqrt(dx * dx + dy * dy);
          if (dist < 0.55) continue;
          ctx.fillStyle = isDark ? "rgba(148, 163, 184, 0.10)" : "rgba(141, 151, 166, 0.16)";
          ctx.beginPath();
          ctx.arc(x, y, Math.max(0.8, 1.0 * clampedScale), 0, Math.PI * 2);
          ctx.fill();
        }
      }
    };

    render();
    const ro = new ResizeObserver(() => render());
    ro.observe(parent);
    window.addEventListener("resize", render);

    return () => {
      ro.disconnect();
      window.removeEventListener("resize", render);
    };
  }, [theme]);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 block h-full w-full"
    />
  );
}
