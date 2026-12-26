import { act, fireEvent, render, screen } from "@testing-library/react";
import { CodeBlock } from "../components/CodeBlock";
import * as chatbotApi from "../api/chatbot";

jest.mock("../api/chatbot", () => ({
  validatePipeline: jest.fn(),
}));

const pipeline = "pipeline {\r\n  agent any\r\n  stages {}\r\n}\r\n";
const passingReport = {
  is_valid: true,
  pipeline_type: "declarative",
  errors: [],
  warnings: [],
  suggestions: ["Add post cleanup"],
  stages: ["Build", "Test"],
};

describe("CodeBlock", () => {
  const copyText = jest.fn();
  const validate = jest.mocked(chatbotApi.validatePipeline);

  beforeEach(() => {
    copyText.mockReset().mockResolvedValue(undefined);
    validate.mockReset();
    Object.assign(navigator, { clipboard: { writeText: copyText } });
  });

  afterEach(() => {
    jest.useRealTimers();
    jest.restoreAllMocks();
  });

  it("only offers copy for an ordinary code block", () => {
    render(<CodeBlock language="python" code="print('hello')" />);

    expect(screen.getByText("python")).toBeInTheDocument();
    expect(screen.getByText("print('hello')")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Copy Code" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Check Pipeline Structure" }),
    ).not.toBeInTheDocument();
  });

  it("detects a Scripted pipeline without a language tag", () => {
    render(<CodeBlock language="" code="  node('agent') { echo 'ready' }" />);

    expect(screen.getByText("Jenkinsfile")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Check Pipeline Structure" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Download Jenkinsfile" }),
    ).toBeInTheDocument();
  });

  it("copies the original code and shows success after the write resolves", async () => {
    let finishWrite!: () => void;
    copyText.mockReturnValueOnce(
      new Promise<void>((resolve) => {
        finishWrite = resolve;
      }),
    );
    render(<CodeBlock language="jenkinsfile" code={pipeline} />);
    fireEvent.click(screen.getByRole("button", { name: "Copy Code" }));

    expect(copyText).toHaveBeenCalledWith(pipeline);
    expect(screen.queryByText("Copied!")).not.toBeInTheDocument();
    await act(async () => finishWrite());
    expect(screen.getByText("Copied!")).toBeInTheDocument();
  });

  it("clears the last success when a new copy attempt fails", async () => {
    copyText
      .mockResolvedValueOnce(undefined)
      .mockRejectedValueOnce(new Error("Permission denied"));
    render(<CodeBlock language="groovy" code={pipeline} />);
    const button = screen.getByRole("button", { name: "Copy Code" });

    await act(async () => fireEvent.click(button));
    expect(screen.getByText("Copied!")).toBeInTheDocument();

    await act(async () => fireEvent.click(button));
    expect(screen.getByText(/Could not copy code/)).toBeInTheDocument();
    expect(screen.queryByText("Copied!")).not.toBeInTheDocument();
  });

  it("replaces the copy timer on repeat and clears it on unmount", async () => {
    jest.useFakeTimers();
    const { unmount } = render(<CodeBlock language="groovy" code={pipeline} />);
    const button = screen.getByRole("button", { name: "Copy Code" });

    await act(async () => fireEvent.click(button));
    act(() => jest.advanceTimersByTime(1500));
    await act(async () => fireEvent.click(button));
    act(() => jest.advanceTimersByTime(500));

    expect(screen.getByText("Copied!")).toBeInTheDocument();
    expect(jest.getTimerCount()).toBe(1);
    unmount();
    expect(jest.getTimerCount()).toBe(0);
  });

  it.each([false, true])(
    "releases the download URL after click (failure %s)",
    (fail) => {
      jest.useFakeTimers();
      const createObjectURL = jest.fn().mockReturnValue("blob:jenkinsfile");
      const revokeObjectURL = jest.fn();
      Object.assign(URL, { createObjectURL, revokeObjectURL });

      const click = jest
        .spyOn(HTMLAnchorElement.prototype, "click")
        .mockImplementation(function (this: HTMLAnchorElement) {
          expect(this.isConnected).toBe(true);
          if (fail) {
            throw new Error("Download failed");
          }
        });

      const { unmount } = render(
        <CodeBlock language="jenkinsfile" code={pipeline} />,
      );
      fireEvent.click(
        screen.getByRole("button", { name: "Download Jenkinsfile" }),
      );

      expect(createObjectURL).toHaveBeenCalledWith(
        expect.objectContaining({
          type: "application/octet-stream",
          size: pipeline.length,
        }),
      );
      expect(click.mock.contexts[0]).toMatchObject({
        download: "Jenkinsfile",
        href: "blob:jenkinsfile",
        isConnected: false,
      });
      if (fail) {
        expect(
          screen.getByText("Could not download the Jenkinsfile."),
        ).toBeInTheDocument();
      }
      expect(revokeObjectURL).not.toHaveBeenCalled();
      unmount();
      act(() => jest.advanceTimersByTime(1000));
      expect(revokeObjectURL).toHaveBeenCalledTimes(1);
      expect(revokeObjectURL).toHaveBeenCalledWith("blob:jenkinsfile");
    },
  );

  it("shows the report and the limits of a passing structural check", async () => {
    validate.mockResolvedValueOnce(passingReport);
    render(<CodeBlock language="groovy" code={pipeline} />);

    await act(async () =>
      fireEvent.click(
        screen.getByRole("button", { name: "Check Pipeline Structure" }),
      ),
    );

    expect(screen.getByText("No structural issues found")).toBeInTheDocument();
    expect(
      screen.getByText(/Jenkins compatibility and runtime behavior/),
    ).toBeInTheDocument();
    expect(screen.getByText("Stages: Build ➔ Test")).toBeInTheDocument();
    expect(screen.getByText(/Add post cleanup/)).toBeInTheDocument();
  });

  it("distinguishes script errors and service failures", async () => {
    validate
      .mockResolvedValueOnce({
        ...passingReport,
        is_valid: false,
        errors: ["Missing required 'agent' directive."],
      })
      .mockResolvedValueOnce(null);
    render(<CodeBlock language="groovy" code="pipeline { stages {} }" />);
    const check = screen.getByRole("button", {
      name: "Check Pipeline Structure",
    });

    await act(async () => fireEvent.click(check));
    expect(
      screen.getByText("Pipeline structural issues found"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Missing required 'agent' directive/),
    ).toBeInTheDocument();

    await act(async () => fireEvent.click(check));
    expect(
      screen.getByText("Validation service unavailable. Try again."),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("validation-result")).not.toBeInTheDocument();
  });

  it("shows structural warnings separately from a clean result", async () => {
    validate.mockResolvedValueOnce({
      ...passingReport,
      warnings: ["Unknown post-condition 'on_error'."],
    });
    render(<CodeBlock language="groovy" code={pipeline} />);
    fireEvent.click(
      screen.getByRole("button", { name: "Check Pipeline Structure" }),
    );

    expect(
      await screen.findByText("Pipeline structural warnings found"),
    ).toBeInTheDocument();
    expect(screen.getByText(/Unknown post-condition/)).toBeInTheDocument();
    expect(
      screen.queryByText("No structural issues found"),
    ).not.toBeInTheDocument();
  });

  it("shows the size limit when the server rejects an oversized Jenkinsfile", async () => {
    validate.mockResolvedValueOnce({ maxLength: 100_000 });
    render(<CodeBlock language="groovy" code={pipeline} />);
    fireEvent.click(
      screen.getByRole("button", { name: "Check Pipeline Structure" }),
    );

    expect(
      await screen.findByText(/exceeds the 100,000-character limit/),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/Validation service unavailable/),
    ).not.toBeInTheDocument();
  });

  it("aborts validation and discards late results across code changes and unmount", async () => {
    let finishCheck!: (report: typeof passingReport) => void;
    validate.mockImplementation(
      () =>
        new Promise((resolve) => {
          finishCheck = resolve;
        }),
    );
    const { rerender, unmount } = render(
      <CodeBlock language="groovy" code={pipeline} />,
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Check Pipeline Structure" }),
    );
    expect(screen.getByText("Checking…")).toBeInTheDocument();
    const firstSignal = validate.mock.calls[0][1];

    rerender(
      <CodeBlock language="groovy" code="node { echo 'different input' }" />,
    );
    expect(firstSignal?.aborted).toBe(true);
    await act(async () => finishCheck(passingReport));
    expect(screen.queryByTestId("validation-result")).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Check Pipeline Structure" }),
    );
    const secondSignal = validate.mock.calls[1][1];
    unmount();
    expect(secondSignal?.aborted).toBe(true);
    await act(async () => finishCheck(passingReport));
  });
});
