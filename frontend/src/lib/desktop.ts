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

function desktopApi(): PywebviewApi | undefined {
  if (typeof window === "undefined") return undefined;
  return (window as PywebviewWindow).pywebview?.api;
}

export function isDesktopClient(): boolean {
  if (typeof window === "undefined") return false;
  return initialDesktopMarker || Boolean(desktopApi()?.change_server);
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
