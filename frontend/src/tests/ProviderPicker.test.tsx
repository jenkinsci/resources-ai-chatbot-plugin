import { render, screen, fireEvent } from "@testing-library/react";
import { ProviderPicker } from "../components/ProviderPicker";
import type { ProviderMetadata } from "../api/chatbot";

const mockProviders: ProviderMetadata[] = [
  {
    id: "local",
    label: "Local Mistral Model",
    model: "llama.cpp",
    configured: true,
  },
  {
    id: "groq",
    label: "Groq API",
    model: "groq/llama-3.1-8b-instant",
    configured: true,
  },
  {
    id: "gemini",
    label: "Gemini API",
    model: "gemini/gemini-3.5-flash-lite",
    configured: false,
  },
];

describe("Provider picker", () => {
  const mockProviderChange = jest.fn();

  beforeEach(() => mockProviderChange.mockClear());

  it("selects a configured provider", () => {
    render(
      <ProviderPicker
        providers={mockProviders}
        selectedProviderId="local"
        onProviderChange={mockProviderChange}
      />,
    );

    fireEvent.click(
      screen.getByRole("button", { name: "Select model provider" }),
    );
    fireEvent.click(screen.getByRole("option", { name: "Groq API" }));

    expect(mockProviderChange).toHaveBeenCalledWith("groq");
  });

  it("does not select an unconfigured provider", () => {
    render(
      <ProviderPicker
        providers={mockProviders}
        selectedProviderId="local"
        onProviderChange={mockProviderChange}
      />,
    );

    fireEvent.click(
      screen.getByRole("button", { name: "Select model provider" }),
    );

    fireEvent.click(
      screen.getByRole("option", {
        name: "Gemini API, API key not configured",
      }),
    );
    expect(mockProviderChange).not.toHaveBeenCalled();
  });

  it("skips unavailable options and restores focus when Escape closes the menu", () => {
    render(
      <ProviderPicker
        providers={mockProviders}
        selectedProviderId="local"
        onProviderChange={mockProviderChange}
      />,
    );

    const trigger = screen.getByRole("button", {
      name: "Select model provider",
    });
    trigger.focus();
    fireEvent.keyDown(trigger, { key: "ArrowUp" });
    const groq = screen.getByRole("option", { name: "Groq API" });
    expect(groq).toHaveFocus();
    fireEvent.keyDown(groq, { key: "Escape" });
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });
});
