import { act, renderHook } from "@testing-library/react";
import fetchMock from "jest-fetch-mock";
import { useContextObserver } from "../utils/useContextObserver";

const flushMicrotasks = async () => {
  await Promise.resolve();
  await Promise.resolve();
};

describe("useContextObserver", () => {
  beforeEach(() => {
    jest.useFakeTimers();
    fetchMock.resetMocks();
    window.history.pushState({}, "", "/");
  });

  afterEach(() => {
    jest.useRealTimers();
    window.history.pushState({}, "", "/");
  });

  it("does not fetch when pathname is not a console page", async () => {
    window.history.pushState({}, "", "/job/sample-pipeline/12/");

    const { result } = renderHook(() => useContextObserver(false));

    await act(async () => {
      await flushMicrotasks();
    });

    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current.buildFailed).toBe(false);
    expect(result.current.buildContext).toBeNull();
    expect(result.current.showToast).toBe(false);
  });

  it("detects failed build and shows toast after 2 seconds", async () => {
    window.history.pushState({}, "", "/job/sample-pipeline/42/console");
    fetchMock.mockResponseOnce(
      JSON.stringify({
        result: "FAILURE",
        number: 42,
        fullDisplayName: "sample-pipeline #42",
      }),
    );

    const { result } = renderHook(() => useContextObserver(false));

    await act(async () => {
      await flushMicrotasks();
    });

    expect(fetchMock).toHaveBeenCalledWith(
      `${window.location.origin}/job/sample-pipeline/42/api/json?tree=result,number,fullDisplayName`,
      { credentials: "same-origin" },
    );
    expect(result.current.buildFailed).toBe(true);
    expect(result.current.buildContext).toEqual({
      buildNumber: 42,
      displayName: "sample-pipeline #42",
    });
    expect(result.current.showToast).toBe(false);

    act(() => {
      jest.advanceTimersByTime(1999);
    });
    expect(result.current.showToast).toBe(false);

    act(() => {
      jest.advanceTimersByTime(1);
    });
    expect(result.current.showToast).toBe(true);
  });

  it("strips trailing slash from /console/ when building status URL", async () => {
    window.history.pushState({}, "", "/job/sample-pipeline/7/console/");
    fetchMock.mockResponseOnce(JSON.stringify({ result: "FAILURE" }));

    const { result } = renderHook(() => useContextObserver(false));

    await act(async () => {
      await flushMicrotasks();
    });

    expect(fetchMock).toHaveBeenCalledWith(
      `${window.location.origin}/job/sample-pipeline/7/api/json?tree=result,number,fullDisplayName`,
      { credentials: "same-origin" },
    );
    expect(result.current.buildFailed).toBe(true);
    expect(result.current.buildContext).toEqual({
      buildNumber: null,
      displayName: null,
    });
  });

  it("does not mark failure or show toast for successful builds", async () => {
    window.history.pushState({}, "", "/job/sample-pipeline/42/console");
    fetchMock.mockResponseOnce(
      JSON.stringify({
        result: "SUCCESS",
        number: 42,
        fullDisplayName: "sample-pipeline #42",
      }),
    );

    const { result } = renderHook(() => useContextObserver(false));

    await act(async () => {
      await flushMicrotasks();
    });

    act(() => {
      jest.advanceTimersByTime(2500);
    });

    expect(result.current.buildFailed).toBe(false);
    expect(result.current.buildContext).toEqual({
      buildNumber: 42,
      displayName: "sample-pipeline #42",
    });
    expect(result.current.showToast).toBe(false);
  });

  it("does not show toast when the chat widget is already open", async () => {
    window.history.pushState({}, "", "/job/sample-pipeline/42/console");
    fetchMock.mockResponseOnce(
      JSON.stringify({
        result: "FAILURE",
        number: 42,
        fullDisplayName: "sample-pipeline #42",
      }),
    );

    const { result } = renderHook(() => useContextObserver(true));

    await act(async () => {
      await flushMicrotasks();
    });

    act(() => {
      jest.advanceTimersByTime(2500);
    });

    expect(result.current.buildFailed).toBe(true);
    expect(result.current.buildContext).toEqual({
      buildNumber: 42,
      displayName: "sample-pipeline #42",
    });
    expect(result.current.showToast).toBe(false);
  });

  it("cancels pending toast timer when chat opens before timeout", async () => {
    window.history.pushState({}, "", "/job/sample-pipeline/42/console");
    fetchMock.mockResponse(
      JSON.stringify({
        result: "FAILURE",
        number: 42,
        fullDisplayName: "sample-pipeline #42",
      }),
    );

    const { result, rerender } = renderHook(
      ({ isChatOpen }: { isChatOpen: boolean }) =>
        useContextObserver(isChatOpen),
      { initialProps: { isChatOpen: false } },
    );

    await act(async () => {
      await flushMicrotasks();
    });

    rerender({ isChatOpen: true });

    await act(async () => {
      await flushMicrotasks();
      jest.advanceTimersByTime(2500);
    });

    expect(result.current.showToast).toBe(false);
  });

  it("ignores late responses when unmounted before fetch resolves", async () => {
    window.history.pushState({}, "", "/job/sample-pipeline/42/console");
    let resolveFetch!: (value: Response) => void;
    fetchMock.mockImplementationOnce(
      () =>
        new Promise<Response>((resolve) => {
          resolveFetch = resolve;
        }),
    );

    const { result, unmount } = renderHook(() => useContextObserver(false));

    unmount();

    await act(async () => {
      resolveFetch(
        new Response(
          JSON.stringify({
            result: "FAILURE",
            number: 42,
            fullDisplayName: "sample-pipeline #42",
          }),
          { status: 200 },
        ),
      );
      await flushMicrotasks();
    });

    expect(result.current.buildFailed).toBe(false);
    expect(result.current.buildContext).toBeNull();
    expect(result.current.showToast).toBe(false);
  });

  it("does not set build failure when status response is not ok", async () => {
    window.history.pushState({}, "", "/job/sample-pipeline/42/console");
    fetchMock.mockResponseOnce("Server error", { status: 500 });

    const { result } = renderHook(() => useContextObserver(false));

    await act(async () => {
      await flushMicrotasks();
    });

    act(() => {
      jest.advanceTimersByTime(2500);
    });

    expect(result.current.buildFailed).toBe(false);
    expect(result.current.buildContext).toBeNull();
    expect(result.current.showToast).toBe(false);
  });

  it("resets build state when fetching build status throws", async () => {
    window.history.pushState({}, "", "/job/sample-pipeline/42/console");
    fetchMock.mockRejectOnce(new Error("Network error"));

    const { result } = renderHook(() => useContextObserver(false));

    await act(async () => {
      await flushMicrotasks();
    });

    expect(result.current.buildFailed).toBe(false);
    expect(result.current.buildContext).toBeNull();
    expect(result.current.showToast).toBe(false);
  });

  it("allows dismissing the toast manually via setShowToast", async () => {
    window.history.pushState({}, "", "/job/sample-pipeline/42/console");
    fetchMock.mockResponseOnce(
      JSON.stringify({
        result: "FAILURE",
        number: 42,
        fullDisplayName: "sample-pipeline #42",
      }),
    );

    const { result } = renderHook(() => useContextObserver(false));

    await act(async () => {
      await flushMicrotasks();
    });

    act(() => {
      jest.advanceTimersByTime(2000);
    });
    expect(result.current.showToast).toBe(true);

    act(() => {
      result.current.setShowToast(false);
    });
    expect(result.current.showToast).toBe(false);
  });
});
