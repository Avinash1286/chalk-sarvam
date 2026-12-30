import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown, type LucideIcon } from "lucide-react";

export interface SelectOption {
  value: string;
  label: string;
  selectedLabel?: string;
  description?: string;
  badge?: { label: string; tone: "positive" | "caution" };
  lang?: string;
}
interface Props {
  label: string;
  value: string;
  options: SelectOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
  menuHeading?: string;
  pill?: { icon: LucideIcon; width: number; title: string };
}

export function SelectMenu({
  label,
  value,
  options,
  onChange,
  disabled = false,
  menuHeading,
  pill,
}: Props) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const typed = useRef({ text: "", time: 0 });
  const reveal = useRef(false);
  const Icon = pill?.icon;
  const isPill = !!pill;
  const menuWidth = pill?.width ?? (menuHeading ? 360 : 280);
  const heightLimit = pill ? 480 : 320;
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [position, setPosition] = useState({
    left: 0,
    top: 0,
    width: menuWidth,
    maxHeight: heightLimit,
    up: false,
    ready: false,
  });
  const selected = options.findIndex((option) => option.value === value);
  const choice = options[selected];
  const displayed = choice?.selectedLabel ?? choice?.label ?? "Unavailable";
  const expanded = open && !disabled;

  function show(index = Math.max(0, selected)) {
    if (disabled) return;
    reveal.current = true;
    setActive(index);
    setOpen(true);
  }
  function choose(index: number) {
    const option = options[index];
    if (!option) return;
    if (option.value !== value) onChange(option.value);
    typed.current.text = "";
    setOpen(false);
    button.current?.focus({ preventScroll: true });
  }

  useLayoutEffect(() => {
    if (!expanded || !button.current || !menu.current) return;
    const viewport = window.visualViewport;
    function place(event?: Event) {
      const list = menu.current;
      if (!list || !button.current || event?.target === list) return;
      const bounds = button.current.getBoundingClientRect();
      const margin = 10,
        gap = 8;
      const left = (viewport?.offsetLeft ?? 0) + margin;
      const right = left + (viewport?.width ?? window.innerWidth) - 2 * margin;
      const top = (viewport?.offsetTop ?? 0) + margin;
      const bottom =
        top + (viewport?.height ?? window.innerHeight) - 2 * margin;
      const below = bottom - bounds.bottom - gap;
      const above = bounds.top - gap - top;
      if (bounds.bottom < top || bounds.top > bottom) {
        setOpen(false);
        return;
      }
      const border = list.offsetHeight - list.clientHeight;
      const needed = Math.min(heightLimit, list.scrollHeight + border);
      const up =
        (isPill && above >= needed) || (below < needed && above > below);
      let maxHeight = Math.min(heightLimit, Math.max(0, up ? above : below));
      // Composer menus have even rows. Keep the last visible script intact.
      const row = list.firstElementChild;
      if (isPill && row instanceof HTMLElement && row.offsetHeight) {
        const inset = border + 2 * row.offsetTop;
        const rows = Math.floor((maxHeight - inset) / row.offsetHeight);
        if (rows > 0) maxHeight = inset + rows * row.offsetHeight;
      }
      const width = Math.min(Math.max(bounds.width, menuWidth), right - left);
      setPosition({
        left: Math.max(left, Math.min(bounds.left, right - width)),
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
    viewport?.addEventListener("resize", place);
    viewport?.addEventListener("scroll", place);
    document.addEventListener("pointerdown", outside);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
      viewport?.removeEventListener("resize", place);
      viewport?.removeEventListener("scroll", place);
      document.removeEventListener("pointerdown", outside);
    };
  }, [expanded, menuWidth, heightLimit, isPill]);

  useEffect(() => {
    if (disabled) setOpen(false);
    if (!expanded) typed.current.text = "";
  }, [disabled, expanded]);

  useLayoutEffect(() => {
    reveal.current = true;
  }, [position.maxHeight]);

  // Scroll the list only. A keyboard choice should never move the lesson
  // underneath it or pull the list back under a finger during a swipe.
  useLayoutEffect(() => {
    const list = menu.current;
    if (!expanded || !position.ready || !list || !reveal.current) return;
    const item = list.querySelector<HTMLElement>(
      '[data-option-index="' + active + '"]',
    );
    if (!item) return;
    reveal.current = false;
    const start = item.offsetTop - 6;
    const end = item.offsetTop + item.offsetHeight + 6;
    if (start < list.scrollTop) list.scrollTop = start;
    else if (end > list.scrollTop + list.clientHeight)
      list.scrollTop = end - list.clientHeight;
  }, [active, expanded, position]);

  function onKey(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.nativeEvent.isComposing) return;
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
      reveal.current = true;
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
      const byName = options.findIndex((option) =>
        option.label.toLowerCase().startsWith(text),
      );
      const index =
        byName >= 0
          ? byName
          : options.findIndex((option) =>
              option.description?.toLowerCase().startsWith(text),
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
        data-option-value={choice?.value}
        aria-expanded={expanded}
        aria-controls={expanded ? id + "-menu" : undefined}
        aria-haspopup="listbox"
        aria-activedescendant={expanded ? id + "-option-" + active : undefined}
        disabled={disabled}
        className={pill ? "wb-pill wb-picker" : "az-model-trigger"}
        title={pill?.title ?? (menuHeading && choice ? displayed : undefined)}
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
        {Icon && <Icon size={15} aria-hidden="true" />}
        <span>{displayed}</span>
        <ChevronDown size={14} aria-hidden="true" />
      </button>
      {expanded &&
        createPortal(
          <div
            ref={menu}
            id={id + "-menu"}
            role="listbox"
            aria-label={label + " options"}
            className={"az-model-menu" + (pill ? " wb-picker-menu" : "")}
            data-side={position.up ? "top" : "bottom"}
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
            {menuHeading && (
              <div aria-hidden="true" className="wb-picker-heading">
                {menuHeading}
              </div>
            )}
            {options.map((option, index) => (
              <div
                key={option.value}
                id={id + "-option-" + index}
                role="option"
                aria-selected={option.value === value}
                data-option-index={index}
                data-option-value={option.value}
                className={
                  "az-model-option" +
                  (active === index ? " is-highlighted" : "")
                }
                onPointerMove={(event) => {
                  if (event.pointerType === "mouse") setActive(index);
                }}
                onClick={() => choose(index)}
              >
                <span>
                  <strong>{option.label}</strong>
                  {option.description && (
                    <small lang={option.lang}>
                      {option.description}
                      {option.badge && (
                        <span className={"wb-option-tag " + option.badge.tone}>
                          {option.badge.label}
                        </span>
                      )}
                    </small>
                  )}
                </span>
                <span aria-hidden="true">
                  {option.value === value && (
                    <Check size={16} strokeWidth={2.25} />
                  )}
                </span>
              </div>
            ))}
          </div>,
          document.body,
        )}
    </>
  );
}
