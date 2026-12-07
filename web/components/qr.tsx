"use client";

import QRCode from "qrcode";
import { useEffect, useState } from "react";

import { Skeleton } from "./ui";

/** A QR code rendered in the browser to a data: URL image (no external service, no innerHTML). */
export function QrImage({ text, alt, size = 192 }: { text: string; alt: string; size?: number }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    QRCode.toDataURL(text, { width: size, margin: 1, errorCorrectionLevel: "M" })
      .then((url) => alive && setSrc(url))
      .catch(() => alive && setSrc(null));
    return () => {
      alive = false;
    };
  }, [text, size]);
  if (!src) return <Skeleton className="size-48 rounded-lg" />;
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={src} alt={alt} width={size} height={size} className="rounded-lg bg-white p-2" />;
}
