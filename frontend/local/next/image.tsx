/** `next/image` for a console with no Next.js server behind it: the image as it is. */
import type { ComponentProps, CSSProperties } from "react";

export interface ImageProps extends Omit<ComponentProps<"img">, "src"> {
  src: string | { src: string; width: number; height: number };
  fill?: boolean;
  priority?: boolean;
  preload?: boolean;
  quality?: number;
  unoptimized?: boolean;
  placeholder?: string;
  blurDataURL?: string;
}

const FILL: CSSProperties = { position: "absolute", inset: 0, width: "100%", height: "100%" };

export default function Image({
  src,
  fill,
  priority,
  preload,
  quality: _quality,
  unoptimized: _unoptimized,
  placeholder: _placeholder,
  blurDataURL: _blurDataURL,
  style,
  loading,
  alt,
  ...props
}: ImageProps) {
  return (
    // The optimiser is a route of the Next.js server.
    // eslint-disable-next-line @next/next/no-img-element
    <img
      decoding="async"
      loading={priority || preload ? "eager" : (loading ?? "lazy")}
      {...props}
      alt={alt}
      src={typeof src === "string" ? src : src.src}
      style={fill ? { ...FILL, ...style } : style}
    />
  );
}
