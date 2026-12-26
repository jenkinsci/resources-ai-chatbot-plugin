import { render, screen, fireEvent, within } from "@testing-library/react";
import { getChatbotText } from "../data/chatbotTexts";
import { Header } from "../components/Header";
import type { Message } from "../model/Message";

const mockMessages: Message[] = [];
describe("Header Component", () => {
  const mockOpenSideBar = jest.fn();
  const mockClearMessages = jest.fn();

  beforeEach(() => {
    mockOpenSideBar.mockReset();
    mockClearMessages.mockReset();
  });

  it("reports the current theme and requests a change", () => {
    const toggle = jest.fn();
    render(
      <Header
        currentSessionId={null}
        isBackendConnected={false}
        openSideBar={mockOpenSideBar}
        clearMessages={mockClearMessages}
        messages={mockMessages}
        theme="dark"
        onToggleTheme={toggle}
      />,
    );
    const button = screen.getByRole("button", { name: "Toggle theme" });
    expect(button).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(button);
    expect(toggle).toHaveBeenCalledTimes(1);
  });

  it("always renders the sidebar toggle button", () => {
    render(
      <Header
        currentSessionId={null}
        isBackendConnected={false}
        openSideBar={mockOpenSideBar}
        clearMessages={mockClearMessages}
        messages={mockMessages}
      />,
    );

    const sidebarButton = screen.getByRole("button", {
      name: "Toggle sidebar",
    });
    expect(sidebarButton).toBeInTheDocument();
  });

  it("does not render clear button when currentSessionId is null", () => {
    render(
      <Header
        currentSessionId={null}
        isBackendConnected={false}
        openSideBar={mockOpenSideBar}
        clearMessages={mockClearMessages}
        messages={mockMessages}
      />,
    );

    const clearButton = screen.queryByRole("button", {
      name: getChatbotText("clearChat"),
    });
    expect(clearButton).not.toBeInTheDocument();
  });

  it("renders clear button when currentSessionId is not null", () => {
    render(
      <Header
        currentSessionId="session-1"
        isBackendConnected={false}
        openSideBar={mockOpenSideBar}
        clearMessages={mockClearMessages}
        messages={mockMessages}
      />,
    );

    const clearButton = screen.getByRole("button", {
      name: getChatbotText("clearChat"),
    });
    expect(clearButton).toBeInTheDocument();
  });

  it("calls openSideBar when sidebar button is clicked", () => {
    render(
      <Header
        currentSessionId={null}
        isBackendConnected={false}
        openSideBar={mockOpenSideBar}
        clearMessages={mockClearMessages}
        messages={mockMessages}
      />,
    );

    const sidebarButton = screen.getByRole("button", {
      name: "Toggle sidebar",
    });
    fireEvent.click(sidebarButton);

    expect(mockOpenSideBar).toHaveBeenCalled();
  });

  it("calls clearMessages with session ID when clear button is clicked", () => {
    render(
      <Header
        currentSessionId="session-1"
        isBackendConnected={false}
        openSideBar={mockOpenSideBar}
        clearMessages={mockClearMessages}
        messages={mockMessages}
      />,
    );

    const clearButton = screen.getByRole("button", {
      name: getChatbotText("clearChat"),
    });
    fireEvent.click(clearButton);

    expect(mockClearMessages).toHaveBeenCalledWith("session-1", clearButton);
  });

  it("shows all export formats and restores focus on Escape", () => {
    render(
      <Header
        currentSessionId="session-1"
        openSideBar={mockOpenSideBar}
        clearMessages={mockClearMessages}
        messages={mockMessages}
      />,
    );

    const exportButton = screen.getByRole("button", { name: "Export chat" });
    fireEvent.click(exportButton);
    const formats = screen.getByRole("group", { name: "Export formats" });
    expect(within(formats).getAllByRole("button")).toHaveLength(4);
    const markdown = within(formats).getByRole("button", { name: /Markdown/ });
    fireEvent.keyDown(markdown, { key: "Escape" });
    expect(formats).not.toBeInTheDocument();
    expect(exportButton).toHaveFocus();
  });

  it("shows connection details on focus and dismisses them on Escape", () => {
    render(
      <Header
        currentSessionId={null}
        isBackendConnected
        localModelUnavailable
        openSideBar={mockOpenSideBar}
        clearMessages={mockClearMessages}
        messages={mockMessages}
      />,
    );

    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("Local model unavailable");
    fireEvent.focus(status);
    expect(screen.getByRole("tooltip")).toHaveTextContent(
      "Jenkinsfile checks still work",
    );
    fireEvent.keyDown(status, { key: "Escape" });
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });
});
