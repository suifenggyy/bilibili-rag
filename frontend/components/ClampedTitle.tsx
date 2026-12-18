"use client";

import { useEffect, useState, type CSSProperties, type FocusEvent, type KeyboardEvent, type MouseEvent } from "react";
import { createPortal } from "react-dom";

export default function ClampedTitle({ text, onClick, style }: {
  text: string;
  onClick?: () => void;
  style?: CSSProperties;
}) {
  const [tip, setTip] = useState<{ left: number; top?: number; bottom?: number } | null>(null);

  function show(element: HTMLElement) {
    if (element.scrollHeight <= element.clientHeight + 1) return;
    const bounds = element.getBoundingClientRect();
    const width = Math.min(400, window.innerWidth - 16);
    setTip({
      left: Math.max(8, Math.min(bounds.left, window.innerWidth - width - 8)),
      ...(bounds.bottom < window.innerHeight / 2
        ? { top: bounds.bottom }
        : { bottom: window.innerHeight - bounds.top }),
    });
  }

  useEffect(() => {
    if (!tip) return;
    const hide = () => setTip(null);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    return () => {
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
    };
  }, [tip]);

  const hide = () => setTip(null);
  const props = {
    className: "clamped-title",
    style,
    onMouseEnter: (event: MouseEvent<HTMLElement>) => show(event.currentTarget),
    onMouseLeave: hide,
    onFocus: (event: FocusEvent<HTMLElement>) => show(event.currentTarget),
    onBlur: hide,
    onKeyDown: (event: KeyboardEvent<HTMLElement>) => { if (event.key === "Escape") hide(); },
  };
  return (
    <>
      {onClick
        ? <button {...props} type="button" onClick={() => { hide(); onClick(); }}>{text}</button>
        : <span {...props} tabIndex={0}>{text}</span>}
      {tip && createPortal(
        <div className="clamped-title-tip" role="tooltip" style={tip}>{text}</div>,
        document.body,
      )}
    </>
  );
}
