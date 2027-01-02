import { act, renderHook } from "@testing-library/react";
import { useContextObserver } from "../utils/useContextObserver";

const buildStatus = (result: string | null) =>
  ({
    ok: true,
    json: async () => ({ result, number: 1, fullDisplayName: "demo #1" }),
  }) as Response;

const waitForToast = () =>
  act(async () => {
    await jest.advanceTimersByTimeAsync(2000);
  });

const finishConsole = async () => {
  act(() => {
    window.dispatchEvent(new Event("jenkins:consoleFinished"));
  });
  await waitForToast();
};

describe("useContextObserver", () => {
  const originalFetch = globalThis.fetch;
  const fetchMock = jest.fn();

  beforeEach(() => {
    jest.useFakeTimers();
    fetchMock.mockReset();
    globalThis.fetch = fetchMock;
    window.history.pushState({}, "", "/job/demo/1/console");
  });

  afterEach(() => {
    jest.useRealTimers();
    globalThis.fetch = originalFetch;
    window.history.pushState({}, "", "/");
  });

  it.each([
    { result: "FAILURE", isChatOpen: false, failed: true, toast: true },
    { result: "FAILURE", isChatOpen: true, failed: true, toast: false },
    { result: "SUCCESS", isChatOpen: false, failed: false, toast: false },
  ])(
    "handles a running build that ends with $result (chat open: $isChatOpen)",
    async ({ result: buildResult, isChatOpen, failed, toast }) => {
      fetchMock
        .mockResolvedValueOnce(buildStatus(null))
        .mockResolvedValueOnce(buildStatus(buildResult));

      const { result } = renderHook(() => useContextObserver(isChatOpen));
      await waitForToast();
      expect(result.current.buildFailed).toBe(false);

      await finishConsole();

      expect(result.current.buildFailed).toBe(failed);
      expect(result.current.showToast).toBe(toast);
    },
  );

  it("does not show a dismissed toast again when the console finishes", async () => {
    fetchMock.mockResolvedValue(buildStatus("FAILURE"));

    const { result } = renderHook(() => useContextObserver(false));
    await waitForToast();
    expect(result.current.showToast).toBe(true);

    act(() => result.current.setShowToast(false));
    await finishConsole();

    expect(result.current.showToast).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("does not check the build status on other pages", async () => {
    window.history.pushState({}, "", "/job/demo/1/");

    renderHook(() => useContextObserver(false));
    await finishConsole();

    expect(fetchMock).not.toHaveBeenCalled();
  });
});
