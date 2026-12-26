import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { createPortal } from "react-dom";

export interface SelectOption {
  value: string;
  label: string;
  description?: string;
}
interface Props {
  label: string;
  value: string;
  options: SelectOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
}

export function SelectMenu({
  label,
  value,
  options,
  onChange,
  disabled = false,
}: Props) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const typed = useRef({ text: "", time: 0 });
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [position, setPosition] = useState({
    left: 0,
    top: 0,
    width: 280,
    maxHeight: 320,
    up: false,
    ready: false,
  });
  const selected = options.findIndex((option) => option.value === value);
  const choice = options[selected];
  const expanded = open && !disabled;

  function show(index = Math.max(0, selected)) {
    if (disabled) return;
    setActive(index);
    setOpen(true);
  }
  function choose(index: number) {
    const option = options[index];
    if (!option) return;
    onChange(option.value);
    setOpen(false);
    button.current?.focus();
  }

  useLayoutEffect(() => {
    if (!expanded || !button.current) return;
    function place() {
      const bounds = button.current!.getBoundingClientRect();
      const margin = 10,
        gap = 6;
      const below = window.innerHeight - bounds.bottom - gap - margin;
      const above = bounds.top - gap - margin;
      const up = below < 230 && above > below;
      const maxHeight = Math.max(60, Math.min(320, up ? above : below));
      const width = Math.min(
        Math.max(bounds.width, 280),
        window.innerWidth - margin * 2,
      );
      setPosition({
        left: Math.max(
          margin,
          Math.min(bounds.left, window.innerWidth - width - margin),
        ),
        top: up ? bounds.top - gap : bounds.bottom + gap,
        width,
        maxHeight,
        up,
        ready: true,
      });
    }
    function outside(event: PointerEvent) {
      if (
        !button.current?.contains(event.target as Node) &&
        !menu.current?.contains(event.target as Node)
      )
        setOpen(false);
    }
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    document.addEventListener("pointerdown", outside);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
      document.removeEventListener("pointerdown", outside);
    };
  }, [expanded]);

  useEffect(() => {
    if (expanded)
      menu.current
        ?.querySelector<HTMLElement>('[data-option-index="' + active + '"]')
        ?.scrollIntoView({ block: "nearest" });
  }, [active, expanded]);

  function onKey(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key === "Escape" && expanded) {
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
      return;
    }
    if (event.key === "Tab") {
      setOpen(false);
      return;
    }
    if (
      ["ArrowDown", "ArrowUp", "Home", "End", "Enter", " "].includes(event.key)
    ) {
      event.preventDefault();
      if (!expanded) {
        show(
          event.key === "Home"
            ? 0
            : event.key === "End"
              ? options.length - 1
              : Math.max(0, selected),
        );
        return;
      }
      if (event.key === "Enter" || event.key === " ") {
        choose(active);
        return;
      }
      setActive((current) =>
        event.key === "Home"
          ? 0
          : event.key === "End"
            ? options.length - 1
            : Math.max(
                0,
                Math.min(
                  options.length - 1,
                  current + (event.key === "ArrowDown" ? 1 : -1),
                ),
              ),
      );
      return;
    }
    if (
      event.key.length === 1 &&
      !event.ctrlKey &&
      !event.metaKey &&
      !event.altKey
    ) {
      const now = Date.now();
      const text =
        (now - typed.current.time < 700 ? typed.current.text : "") +
        event.key.toLowerCase();
      typed.current = { text, time: now };
      const index = options.findIndex((option) =>
        option.label.toLowerCase().startsWith(text),
      );
      if (index >= 0) {
        event.preventDefault();
        show(index);
      }
    }
  }

  return (
    <>
      <button
        ref={button}
        type="button"
        role="combobox"
        aria-label={label}
        aria-expanded={expanded}
        aria-controls={expanded ? id + "-menu" : undefined}
        aria-haspopup="listbox"
        aria-activedescendant={expanded ? id + "-option-" + active : undefined}
        disabled={disabled}
        className="az-model-trigger"
        onClick={() => (expanded ? setOpen(false) : show())}
        onKeyDown={onKey}
        onBlur={(event) => {
          if (
            event.relatedTarget &&
            !menu.current?.contains(event.relatedTarget as Node)
          )
            setOpen(false);
        }}
      >
        <span>{choice?.label ?? "Unavailable"}</span>
        <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
          <path
            d="m4 6 4 4 4-4"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </button>
      {expanded &&
        createPortal(
          <div
            ref={menu}
            id={id + "-menu"}
            role="listbox"
            aria-label={label + " options"}
            className="az-model-menu"
            style={{
              position: "fixed",
              left: position.left,
              top: position.top,
              width: position.width,
              maxHeight: position.maxHeight,
              transform: position.up ? "translateY(-100%)" : undefined,
              visibility: position.ready ? "visible" : "hidden",
            }}
            onMouseDown={(event) => {
              if ((event.target as HTMLElement).closest("[role=option]"))
                event.preventDefault();
            }}
          >
            {options.map((option, index) => (
              <div
                key={option.value}
                id={id + "-option-" + index}
                role="option"
                aria-selected={option.value === value}
                data-option-index={index}
                className={
                  "az-model-option" +
                  (active === index ? " is-highlighted" : "")
                }
                onPointerMove={() => setActive(index)}
                onClick={() => choose(index)}
              >
                <span>
                  <strong>{option.label}</strong>
                  {option.description && <small>{option.description}</small>}
                </span>
                <span aria-hidden="true">
                  {option.value === value ? "✓" : ""}
                </span>
              </div>
            ))}
          </div>,
          document.body,
        )}
    </>
  );
}
