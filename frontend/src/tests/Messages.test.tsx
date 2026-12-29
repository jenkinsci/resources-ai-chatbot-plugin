import { render, screen, fireEvent } from "@testing-library/react";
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

  it("shows a build log in a user message unchanged", () => {
    const log = [
      "java.lang.NullPointerException",
      "\tat hudson.FilePath.<init>(FilePath.java:12)",
      "[ERROR] Failed to execute goal [org.foo:bar] (default) on project x",
      "+ python __init__.py",
    ].join("\n");

    const { container } = render(
      <Messages
        messages={[{ id: "3", sender: "user", text: log }]}
        isLoading={false}
        loadingStatus={null}
      />,
    );

    expect(container.querySelector(".chatbot-message-text")?.textContent).toBe(
      log,
    );
  });

  it("keeps inline code in a reply as written", () => {
    const { container } = render(
      <Messages
        messages={[
          {
            id: "3",
            sender: "jenkins-bot",
            text: "**Run** `build <job-name>` and check ``Map<String, String>`` in `__init__.py`.",
          },
        ]}
        isLoading={false}
        loadingStatus={null}
      />,
    );

    expect(container.querySelector(".chatbot-message-text")?.textContent).toBe(
      "Run build <job-name> and check Map<String, String> in __init__.py.",
    );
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

  it.each(["c++", "c#", "typescript {1,3} title=example"])(
    "uses the first token of the fence info string %s",
    (info) => {
      render(
        <Messages
          messages={[
            {
              id: "info-string",
              sender: "jenkins-bot",
              text: `Before\n\n\`\`\`${info}\n  example();\n\`\`\`\n\nAfter`,
            },
          ]}
          isLoading={false}
          loadingStatus={null}
        />,
      );
      expect(screen.getByText(info.split(" ")[0])).toBeInTheDocument();
      const code = screen.getByLabelText("Code sample");
      expect(code.textContent).toBe("  example();\n");
      expect(code).not.toContainElement(screen.getByText("After"));
    },
  );

  it.each([
    ["~~~sh\r\n  echo ok\r\n~~~~", "  echo ok\r\n"],
    ["> > ```js\n> >   test()\n> > ```", "  test()\n"],
    ["1. ~~~py\n     print(1)\n   ~~~", "  print(1)\n"],
    ["```txt\n~~~\n```", "~~~\n"],
  ])("renders the code in %s without Markdown containers", (text, code) => {
    render(
      <Messages
        messages={[{ id: "sample", sender: "jenkins-bot", text }]}
        isLoading={false}
        loadingStatus={null}
      />,
    );
    expect(screen.getByLabelText("Code sample").textContent).toBe(code);
  });

  it("keeps unfinished tilde fences intact when a different marker arrives", () => {
    const text = "~~~~sh\necho ok\n~~~\n```";
    render(
      <Messages
        messages={[{ id: "sample", sender: "jenkins-bot", text }]}
        isLoading
        loadingStatus={null}
      />,
    );
    expect(screen.queryByLabelText("Code sample")).toBeNull();
    expect(screen.getByText(/~~~~sh/).textContent).toBe(text);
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

  it("jumps directly to saved history and animates new messages", () => {
    const { rerender } = render(
      <Messages
        messages={exampleMessages}
        isLoading={false}
        loadingStatus={null}
      />,
    );
    expect(
      window.HTMLElement.prototype.scrollIntoView,
    ).toHaveBeenLastCalledWith({ behavior: "instant" });
    rerender(
      <Messages
        messages={[
          ...exampleMessages,
          { id: "3", sender: "user", text: "Next" },
        ]}
        isLoading={false}
        loadingStatus={null}
      />,
    );
    expect(
      window.HTMLElement.prototype.scrollIntoView,
    ).toHaveBeenLastCalledWith({ behavior: "smooth" });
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

  it("edits and retries the corresponding user prompt without changing history", () => {
    const send = jest.fn();
    render(
      <Messages
        messages={exampleMessages}
        isLoading={false}
        loadingStatus={null}
        onSendPrompt={send}
      />,
    );
    fireEvent.click(screen.getByTitle("Retry"));
    expect(send).toHaveBeenCalledWith("Hello");
    fireEvent.click(screen.getByTitle("Edit message"));
    fireEvent.change(screen.getByLabelText("Edit message"), {
      target: { value: "  Revised  " },
    });
    expect(screen.queryByText("Hello")).toBeNull();
    expect(screen.getByLabelText("Edit message")).toHaveFocus();
    fireEvent.click(screen.getByText("Confirm"));
    expect(send).toHaveBeenLastCalledWith("Revised");
    expect(screen.getByText("Hello")).toBeInTheDocument();
  });

  it("does not retry attachments from metadata alone", () => {
    const file = {
      filename: "test.log",
      type: "text" as const,
      mimeType: "text/plain",
      size: 2,
    };
    render(
      <Messages
        messages={[
          { ...exampleMessages[0], files: [file] },
          exampleMessages[1],
        ]}
        isLoading={false}
        loadingStatus={null}
        onSendPrompt={jest.fn()}
      />,
    );
    expect(screen.queryByTitle("Retry")).toBeNull();
    expect(screen.queryByTitle("Edit message")).toBeNull();
  });

  it("copies the original response and announces a rejected clipboard write", async () => {
    const writeText = jest
      .fn()
      .mockRejectedValueOnce(new Error("denied"))
      .mockResolvedValueOnce(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(
      <Messages
        messages={[exampleMessages[1]]}
        isLoading={false}
        loadingStatus={null}
      />,
    );
    fireEvent.click(screen.getByTitle("Copy message"));
    expect(
      await screen.findByText("Could not copy message."),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByTitle("Copy message"));
    expect(await screen.findByText("Message copied.")).toBeInTheDocument();
    expect(writeText).toHaveBeenCalledWith("Hi there!");
  });

  it("renders readable reply text and keeps the raw message available for copying", async () => {
    const text = "**Build** with `mvn test`";
    const writeText = jest.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(
      <Messages
        messages={[{ ...exampleMessages[1], text }]}
        isLoading={false}
        loadingStatus={null}
      />,
    );
    expect(screen.getByText("Build with mvn test")).toBeInTheDocument();
    fireEvent.click(screen.getByTitle("Copy message"));
    await screen.findByText("Message copied.");
    expect(writeText).toHaveBeenCalledWith(text);
  });
  it("cancels edits on Escape and submits on Enter without sending during composition", () => {
    const send = jest.fn();
    render(
      <Messages
        messages={exampleMessages}
        isLoading={false}
        loadingStatus={null}
        onSendPrompt={send}
      />,
    );
    fireEvent.click(screen.getByTitle("Edit message"));
    const draft = screen.getByLabelText("Edit message");
    fireEvent.keyDown(draft, { key: "Enter", isComposing: true });
    fireEvent.keyDown(draft, { key: "Enter", shiftKey: true });
    fireEvent.keyDown(draft, { key: "Escape" });
    expect(send).not.toHaveBeenCalled();
    expect(screen.getByText("Hello")).toBeInTheDocument();
    fireEvent.click(screen.getByTitle("Edit message"));
    fireEvent.keyDown(screen.getByLabelText("Edit message"), { key: "Enter" });
    expect(send).toHaveBeenCalledWith("Hello");
  });
});
