import type { CSSProperties } from "react";
import { cn } from "@/lib/utils";
import openaiSvg from "@/assets/openai.svg?raw";

interface AppGlyphProps {
  name: string;
  accent: string;
  adapterId?: string | null;
  size?: number;
  className?: string;
  badgeClassName?: string;
}

/**
 * CC Switch 的 OpenAI/ChatGPT 应用图标（从它 src/icons/extracted/openai.svg 拷来）。
 * 内联 SVG（fill=currentColor）：浅色/深色主题下跟着所在容器的文字色走。
 */
export function OpenAIMark({
  className,
  style,
}: {
  className?: string;
  style?: CSSProperties;
}) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "inline-flex shrink-0 items-center justify-center [&>svg]:block [&>svg]:h-full [&>svg]:w-full",
        className,
      )}
      style={style}
      dangerouslySetInnerHTML={{ __html: openaiSvg }}
    />
  );
}

/**
 * 应用/实例头像：chatgpt 适配器直接显示 CC Switch 的 OpenAI 图标；
 * 其它 MindMux 适配器没有品牌图标文件，沿用 accent 色 + 名称首字生成同尺寸圆角方块。
 */
export function AppGlyph({
  name,
  accent,
  adapterId,
  size = 20,
  className,
}: AppGlyphProps) {
  if (adapterId === "chatgpt") {
    return (
      <span
        aria-hidden="true"
        className={cn(
          "inline-flex shrink-0 items-center justify-center text-fg-1",
          className,
        )}
        style={{ width: size + 2, height: size + 2 }}
      >
        <OpenAIMark style={{ width: size, height: size }} />
      </span>
    );
  }
  const initial = (name || "?").trim().slice(0, 1).toUpperCase();
  return (
    <span
      aria-hidden="true"
      className={cn(
        "inline-flex shrink-0 items-center justify-center rounded-[5px] font-semibold leading-none text-white",
        className,
      )}
      style={{
        width: size,
        height: size,
        backgroundColor: accent,
        fontSize: Math.max(9, Math.round(size * 0.56)),
      }}
    >
      {initial}
    </span>
  );
}
