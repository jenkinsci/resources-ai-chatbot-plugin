import { render, screen } from "@testing-library/react";
import { Messages } from "../components/Messages";
import { type Message } from "../model/Message";
import { getChatbotText } from "../data/chatbotTexts";

jest.mock("../data/chatbotTexts", () => ({
  getChatbotText: (key: string) => {
    if (key === "generatingMessage") return "Generating reply...";
    return key;
  },
}));

describe("Messages component", () => {
  const exampleMessages: Message[] = [
    { id: "1", sender: "user", text: "Hello" },
    { id: "2", sender: "jenkins-bot", text: "Hi there!" },
  ];

  beforeAll(() => {
    window.HTMLElement.prototype.scrollIntoView = jest.fn();
  });

  it("renders a single message", () => {
    render(
      <Messages
        messages={[exampleMessages[0]]}
        isLoading={false}
        loadingStatus={null}
      />,
    );
    expect(screen.getByText("Hello")).toBeInTheDocument();
  });

  it("renders multiple messages", () => {
    render(
      <Messages
        messages={exampleMessages}
        isLoading={false}
        loadingStatus={null}
      />,
    );
    expect(screen.getByText("Hello")).toBeInTheDocument();
    expect(screen.getByText("Hi there!")).toBeInTheDocument();
  });

  it("preserves line breaks within paragraphs and separates blank lines", () => {
    const multiLineMessage: Message = {
      id: "3",
      sender: "user",
      text: "Line 1\r\nLine 2\r\n\r\nLine 3\r\n",
    };

    const { container } = render(
      <Messages
        messages={[multiLineMessage]}
        isLoading={false}
        loadingStatus={null}
      />,
    );

    const paragraphs = container.querySelectorAll(".chatbot-message-text");
    expect(Array.from(paragraphs, (element) => element.textContent)).toEqual([
      "Line 1\nLine 2",
      "Line 3",
    ]);
  });

  it("renders loading message when loading is true", () => {
    render(
      <Messages
        messages={[]}
        isLoading={true}
        loadingStatus={getChatbotText("generatingMessage")}
      />,
    );
    expect(
      screen.getByText(getChatbotText("generatingMessage")),
    ).toBeInTheDocument();
  });

  it("preserves tabs, trailing spaces, and CRLF inside a padded fence", () => {
    const code = "\tstage('Build') { echo 'hi' }  \r\n\r\n";
    const { container } = render(
      <Messages
        messages={[
          {
            id: "fenced",
            sender: "jenkins-bot",
            text:
              "Jenkinsfile\r\n \t```  groovy \t\r\n" +
              code +
              "  ```\t \r\nDone",
          },
        ]}
        isLoading={false}
        loadingStatus={null}
      />,
    );

    expect(container.querySelector("pre code")?.textContent).toBe(code);
    expect(screen.getByText(/Done/)).toBeInTheDocument();
    const reply = container.querySelector(".chatbot-message-bubble");
    expect(
      Array.from(reply?.children ?? [], (element) => element.tagName),
    ).toEqual(["P", "DIV", "P"]);
  });

  it("renders incomplete streamed fences as text until the matching closer arrives", () => {
    const text = "````\n  echo 'hi'\n```\n";
    const message = { id: "stream", sender: "jenkins-bot", text } as const;
    const { container, rerender } = render(
      <Messages messages={[message]} isLoading loadingStatus={null} />,
    );

    expect(screen.queryByTestId("code-block")).not.toBeInTheDocument();
    expect(screen.getByText(/echo 'hi'/)).toBeInTheDocument();

    rerender(
      <Messages
        messages={[{ ...message, text: text + "````" }]}
        isLoading={false}
        loadingStatus={null}
      />,
    );
    expect(container.querySelector("pre code")?.textContent).toBe(
      "  echo 'hi'\n```\n",
    );
  });

  it("keeps legacy inline fences in saved messages readable", () => {
    const { container } = render(
      <Messages
        messages={[
          {
            id: "inline",
            sender: "jenkins-bot",
            text: "Use ```sh echo 'hi'``` here.",
          },
        ]}
        isLoading={false}
        loadingStatus={null}
      />,
    );
    expect(container.querySelector("pre code")?.textContent).toBe(" echo 'hi'");
    expect(screen.getByText(/here\./)).toBeInTheDocument();
  });

  it("calls scrollIntoView when messages change", () => {
    const { rerender } = render(
      <Messages messages={[]} isLoading={false} loadingStatus={null} />,
    );

    const scrollMock = window.HTMLElement.prototype.scrollIntoView as jest.Mock;
    scrollMock.mockClear();

    rerender(
      <Messages
        messages={[{ id: "1", sender: "user", text: "Hello" }]}
        isLoading={false}
        loadingStatus={null}
      />,
    );

    expect(scrollMock).toHaveBeenCalledWith({ behavior: "smooth" });
  });
});
