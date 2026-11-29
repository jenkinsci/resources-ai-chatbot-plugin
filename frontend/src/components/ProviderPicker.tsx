import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { Check, ChevronDown, TriangleAlert } from "lucide-react";
import type { ProviderMetadata } from "../api/chatbot";
import { STATIC_BASE_URL } from "../config";
import { chatbotStyles } from "../styles/styles";

const providerIcons: Record<string, string> = {
  anthropic: "anthropic",
  gemini: "gemini",
  groq: "groq",
  local: "mistral",
  mistral: "mistral",
  mistralai: "mistral",
  openai: "chatgpt",
  openrouter: "openrouter",
};

interface ProviderPickerProps {
  providers: ProviderMetadata[];
  selectedProviderId: string;
  onProviderChange: (providerId: string) => void;
}

const focusProviderOption = (picker: HTMLElement | null, key: string) => {
  const options = Array.from(
    picker?.querySelectorAll<HTMLButtonElement>(
      '[role="option"]:not([aria-disabled="true"])',
    ) ?? [],
  );
  if (options.length === 0) return;

  if (key === "Home" || key === "End") {
    options[key === "Home" ? 0 : options.length - 1].focus();
    return;
  }

  const current = options.findIndex(
    (option) => option === document.activeElement,
  );
  const next = key === "ArrowDown" ? current + 1 : Math.max(0, current) - 1;
  options[(next + options.length) % options.length].focus();
};

export const ProviderPicker = ({
  providers,
  selectedProviderId,
  onProviderChange,
}: ProviderPickerProps) => {
  const menuId = useId();
  const pickerRef = useRef<HTMLDivElement>(null);
  const controlRef = useRef<HTMLButtonElement>(null);
  const focusOnOpen = useRef<"Home" | "End" | null>(null);
  const [isOpen, setIsOpen] = useState(false);
  const selected =
    providers.find((provider) => provider.id === selectedProviderId) ??
    providers[0];

  useEffect(() => {
    if (!isOpen) return;

    const dismissOutside = (event: PointerEvent) => {
      if (!pickerRef.current?.contains(event.target as Node)) setIsOpen(false);
    };

    document.addEventListener("pointerdown", dismissOutside);
    return () => document.removeEventListener("pointerdown", dismissOutside);
  }, [isOpen]);

  useLayoutEffect(() => {
    if (!isOpen || !focusOnOpen.current) return;

    focusProviderOption(pickerRef.current, focusOnOpen.current);
    focusOnOpen.current = null;
  }, [isOpen]);

  const closeAndFocus = () => {
    setIsOpen(false);
    controlRef.current?.focus();
  };

  if (!selected) return null;

  return (
    <div
      ref={pickerRef}
      className="chatbot-provider-selector"
      onBlur={(event) => {
        if (
          event.relatedTarget &&
          !event.currentTarget.contains(event.relatedTarget)
        ) {
          setIsOpen(false);
        }
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape" && isOpen) {
          event.preventDefault();
          closeAndFocus();
        }
      }}
    >
      <button
        ref={controlRef}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={isOpen}
        aria-controls={isOpen ? menuId : undefined}
        aria-label="Select model provider"
        aria-describedby={`${menuId}-selection`}
        className="chatbot-provider-control"
        title={selected.label}
        onClick={() => {
          if (!isOpen) focusOnOpen.current = "Home";
          setIsOpen(!isOpen);
        }}
        onKeyDown={(event) => {
          if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
          event.preventDefault();
          const edge = event.key === "ArrowDown" ? "Home" : "End";
          if (isOpen) {
            focusProviderOption(pickerRef.current, edge);
          } else {
            focusOnOpen.current = edge;
            setIsOpen(true);
          }
        }}
      >
        <span id={`${menuId}-selection`}>{selected.label}</span>
        <ChevronDown size={14} aria-hidden="true" />
      </button>
      {isOpen && (
        <div
          id={menuId}
          role="listbox"
          aria-label="Available model providers"
          className="chatbot-provider-menu"
          onKeyDown={(event) => {
            const { key } = event;
            if (
              key !== "ArrowDown" &&
              key !== "ArrowUp" &&
              key !== "Home" &&
              key !== "End"
            )
              return;
            event.preventDefault();
            focusProviderOption(event.currentTarget, key);
          }}
        >
          {providers.map((provider) => {
            const unavailable = provider.id !== "local" && !provider.configured;
            const isSelected = provider.id === selected.id;
            const icon = providerIcons[provider.id.toLowerCase()] ?? "default";

            return (
              <button
                key={provider.id}
                type="button"
                role="option"
                tabIndex={-1}
                aria-selected={isSelected}
                aria-disabled={unavailable}
                aria-label={
                  unavailable
                    ? `${provider.label}, API key not configured`
                    : provider.label
                }
                className="chatbot-provider-option"
                onClick={() => {
                  if (unavailable) return;
                  onProviderChange(provider.id);
                  closeAndFocus();
                }}
              >
                <span
                  style={chatbotStyles.providerOptionIcon}
                  aria-hidden="true"
                >
                  <img
                    src={`${STATIC_BASE_URL}/icons/providers/${icon}.svg`}
                    alt=""
                    style={chatbotStyles.providerOptionLogo}
                  />
                </span>
                <span style={chatbotStyles.providerOptionText}>
                  <span style={chatbotStyles.providerOptionLabel}>
                    {provider.label}
                  </span>
                  <span
                    style={chatbotStyles.providerOptionModel}
                    title={provider.model}
                  >
                    {provider.model}
                  </span>
                </span>
                {isSelected && <Check size={15} aria-hidden="true" />}
                {unavailable && (
                  <span
                    className="chatbot-provider-warning"
                    title="API key not configured"
                  >
                    <TriangleAlert size={14} aria-hidden="true" />
                  </span>
                )}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
};
