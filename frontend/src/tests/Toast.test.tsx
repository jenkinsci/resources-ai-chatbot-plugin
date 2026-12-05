import { fireEvent, render, screen } from "@testing-library/react";
import { ProactiveToast } from "../components/Toast";

describe("ProactiveToast component", () => {
  const mockOnConfirm = jest.fn();
  const mockOnDismiss = jest.fn();

  beforeEach(() => {
    mockOnConfirm.mockReset();
    mockOnDismiss.mockReset();
  });

  it("renders default failure message when buildContext is not provided", () => {
    render(
      <ProactiveToast onConfirm={mockOnConfirm} onDismiss={mockOnDismiss} />,
    );

    expect(screen.getByText("Jenkins Assistant")).toBeInTheDocument();
    expect(screen.getByText("Build failure detected")).toBeInTheDocument();
    expect(
      screen.getByText("Would you like Jenkins Assistant to analyze the logs?"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Not now" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Analyze" })).toBeInTheDocument();
  });

  it("renders fallback heading when buildContext has null buildNumber", () => {
    render(
      <ProactiveToast
        onConfirm={mockOnConfirm}
        onDismiss={mockOnDismiss}
        buildContext={{ buildNumber: null, displayName: "demo-job" }}
      />,
    );

    expect(screen.getByText("Build failure detected")).toBeInTheDocument();
  });

  it("renders build number when buildContext includes buildNumber", () => {
    render(
      <ProactiveToast
        onConfirm={mockOnConfirm}
        onDismiss={mockOnDismiss}
        buildContext={{ buildNumber: 42, displayName: "demo-job #42" }}
      />,
    );

    expect(screen.getByText("Build #42 failed")).toBeInTheDocument();
  });

  it("calls onConfirm when Analyze button is clicked", () => {
    render(
      <ProactiveToast
        onConfirm={mockOnConfirm}
        onDismiss={mockOnDismiss}
        buildContext={null}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Analyze" }));

    expect(mockOnConfirm).toHaveBeenCalledTimes(1);
    expect(mockOnDismiss).not.toHaveBeenCalled();
  });

  it("calls onDismiss when Not now button is clicked", () => {
    render(
      <ProactiveToast
        onConfirm={mockOnConfirm}
        onDismiss={mockOnDismiss}
        buildContext={null}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Not now" }));

    expect(mockOnDismiss).toHaveBeenCalledTimes(1);
    expect(mockOnConfirm).not.toHaveBeenCalled();
  });
});
