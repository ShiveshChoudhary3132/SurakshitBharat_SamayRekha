import type { KeyboardEvent } from "react";

/** Props that make a non-button element (card, table row, cell, SVG group) reachable with Tab
 *  and activated with Enter or Space, as a mouse click would. Pass role=undefined for table rows
 *  so they keep their row semantics. */
export function activate(fn: () => void, role: string | undefined = "button") {
  return {
    role,
    tabIndex: 0,
    onClick: fn,
    onKeyDown: (e: KeyboardEvent) => {
      if (e.target !== e.currentTarget) return; // a nested control handles its own keys
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        fn();
      }
    },
  };
}
