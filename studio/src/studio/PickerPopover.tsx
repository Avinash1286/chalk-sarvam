import { useId, useLayoutEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import { ChevronDown } from "lucide-react";

export function PickerPopover({
  label,
  children,
  disabled,
  title,
}: {
  label: ReactNode;
  children: ReactNode;
  disabled?: boolean;
  title: string;
}) {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState({
    left: 0,
    top: 0,
    width: 360,
    maxHeight: 400,
    up: false,
  });
  const trigger = useRef<HTMLButtonElement>(null),
    popup = useRef<HTMLDivElement>(null);
  const id = useId();
  useLayoutEffect(() => {
    if (!open) return;
    function place() {
      const box = trigger.current?.getBoundingClientRect();
      if (!box) return;
      const below = innerHeight - box.bottom - 16,
        above = box.top - 16;
      const up = below < 310 && above > below;
      const width = Math.min(360, innerWidth - 24);
      setPosition({
        left: Math.max(12, Math.min(box.left, innerWidth - width - 12)),
        top: up ? box.top - 8 : box.bottom + 8,
        width,
        maxHeight: Math.max(100, up ? above : below),
        up,
      });
    }
    function outside(event: PointerEvent) {
      const node = event.target as HTMLElement;
      if (
        !trigger.current?.contains(node) &&
        !popup.current?.contains(node) &&
        !node.closest(".az-model-menu")
      )
        setOpen(false);
    }
    function keyboard(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        trigger.current?.focus();
      }
    }
    place();
    addEventListener("resize", place);
    addEventListener("scroll", place, true);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", keyboard);
    return () => {
      removeEventListener("resize", place);
      removeEventListener("scroll", place, true);
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", keyboard);
    };
  }, [open]);
  return (
    <>
      <button
        ref={trigger}
        type="button"
        disabled={disabled}
        aria-label={title}
        aria-expanded={open && !disabled}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((value) => !value)}
        className="wb-pill max-w-full"
      >
        <span className="flex min-w-0 items-center gap-1.5 truncate">
          {label}
        </span>
        <ChevronDown className="size-3 shrink-0" />
      </button>
      {open &&
        !disabled &&
        createPortal(
          <div
            ref={popup}
            id={id}
            role="group"
            aria-label={title}
            className="wb-control-popover scrollbar-thin"
            style={{
              position: "fixed",
              left: position.left,
              top: position.top,
              width: position.width,
              maxHeight: position.maxHeight,
              transform: position.up ? "translateY(-100%)" : undefined,
            }}
          >
            {children}
          </div>,
          document.body,
        )}
    </>
  );
}
