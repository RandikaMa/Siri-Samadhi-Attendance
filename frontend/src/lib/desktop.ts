import { useEffect, useState } from "react";

type PywebviewApi = {
  change_server?: () => Promise<unknown> | unknown;
};

type PywebviewWindow = Window & {
  pywebview?: {
    api?: PywebviewApi;
  };
};

const initialDesktopMarker =
  typeof window !== "undefined" &&
  new URLSearchParams(window.location.search).get("desktop") === "1";

const initialSetupUrl = (() => {
  if (typeof window === "undefined") return null;
  const value = new URLSearchParams(window.location.search).get("setup");
  if (!value) return null;
  try {
    const parsed = new URL(value);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.toString();
    }
  } catch {
    return null;
  }
  return null;
})();

function desktopApi(): PywebviewApi | undefined {
  if (typeof window === "undefined") return undefined;
  return (window as PywebviewWindow).pywebview?.api;
}

export function isDesktopClient(): boolean {
  if (typeof window === "undefined") return false;
  return (
    initialDesktopMarker ||
    Boolean(initialSetupUrl) ||
    Boolean(desktopApi()?.change_server)
  );
}

function waitForDesktopApi(timeoutMs = 5000): Promise<PywebviewApi | undefined> {
  const existing = desktopApi();
  if (existing?.change_server) return Promise.resolve(existing);

  return new Promise((resolve) => {
    let settled = false;
    let interval = 0;
    let timer = 0;

    const cleanup = () => {
      window.clearTimeout(timer);
      window.clearInterval(interval);
      window.removeEventListener("pywebviewready", onReady);
    };

    const finish = () => {
      if (settled) return;
      const found = desktopApi();
      if (!found?.change_server) return;
      settled = true;
      cleanup();
      resolve(found);
    };

    const onReady = () => finish();

    timer = window.setTimeout(() => {
      if (settled) return;
      settled = true;
      cleanup();
      resolve(desktopApi());
    }, timeoutMs);

    interval = window.setInterval(finish, 150);
    window.addEventListener("pywebviewready", onReady);
    finish();
  });
}

export async function changeDesktopServer(): Promise<boolean> {
  // Prefer direct navigation to the local setup page: it works regardless of
  // whether the WebView has injected the pywebview JS bridge.
  if (initialSetupUrl) {
    window.location.assign(initialSetupUrl);
    return true;
  }
  const bridge = await waitForDesktopApi();
  if (!bridge?.change_server) return false;
  try {
    await bridge.change_server();
    return true;
  } catch {
    return false;
  }
}

export function useDesktopClient(): boolean {
  const [desktop, setDesktop] = useState<boolean>(() => isDesktopClient());

  useEffect(() => {
    if (desktop) return;
    const onReady = () => setDesktop(isDesktopClient());
    window.addEventListener("pywebviewready", onReady);
    const interval = window.setInterval(() => {
      if (isDesktopClient()) setDesktop(true);
    }, 500);
    return () => {
      window.removeEventListener("pywebviewready", onReady);
      window.clearInterval(interval);
    };
  }, [desktop]);

  return desktop;
}
