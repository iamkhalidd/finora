"use client";

import { useEffect, useState } from "react";

/**
 * The part of the screen the user can actually see. When a phone keyboard opens, iOS
 * shrinks only the visual viewport (and may scroll it); Android may resize the page.
 * Pinning a screen to this keeps a composer right above the keyboard on both.
 */
export function useVisibleViewport() {
  const [box, setBox] = useState<{ height: number; top: number } | null>(null);

  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv) return;
    let frame = 0;
    const update = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => setBox({ height: vv.height, top: vv.offsetTop }));
    };
    update();
    vv.addEventListener("resize", update);
    vv.addEventListener("scroll", update);
    return () => {
      cancelAnimationFrame(frame);
      vv.removeEventListener("resize", update);
      vv.removeEventListener("scroll", update);
    };
  }, []);

  return box;
}
