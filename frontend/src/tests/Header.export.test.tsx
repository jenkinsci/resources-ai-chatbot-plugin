import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Header } from "../components/Header";
import { exportAsDocx, exportAsPdf } from "../utils/exportchat";

jest.mock("../utils/exportchat", () => ({
  exportAsTxt: jest.fn(),
  exportAsMd: jest.fn(),
  exportAsDocx: jest.fn(),
  exportAsPdf: jest.fn(),
}));

describe("Header export errors", () => {
  it.each([
    [".docx", exportAsDocx],
    [".pdf", exportAsPdf],
  ])("tells the user when the %s export fails", async (label, exportChat) => {
    const alertSpy = jest.spyOn(window, "alert").mockImplementation(() => {});
    const errorSpy = jest.spyOn(console, "error").mockImplementation(() => {});
    (exportChat as jest.Mock).mockRejectedValueOnce(new Error("chunk failed"));

    render(
      <Header
        currentSessionId="s1"
        clearMessages={jest.fn()}
        openSideBar={jest.fn()}
        messages={[]}
      />,
    );
    fireEvent.click(screen.getByLabelText("Export chat"));
    fireEvent.click(screen.getByText(label));

    await waitFor(() =>
      expect(alertSpy).toHaveBeenCalledWith(
        expect.stringContaining("Could not export the chat"),
      ),
    );
    alertSpy.mockRestore();
    errorSpy.mockRestore();
  });
});
