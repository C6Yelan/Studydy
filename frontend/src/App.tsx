/**
 * 依登入狀態與網址切換整站畫面。
 *
 * 主要內容：登入恢復與失效處理、跨分頁帳號同步、登入後導覽。
 * 關係：由 main.tsx 掛載，透過 StudydyApiClient 管理工作階段並交給 AppShell 與 MaterialFlow。
 * 流程位置：瀏覽器網址和登入狀態 → App → 登入頁或登入後的功能頁。
 */

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiClientError, errorMessage, StudydyApiClient } from "./api/client";
import type { LearnerIdentity } from "./api/contracts";
import { readSessionHint, saveSessionHint } from "./api/session-hint";
import { AppShell } from "./app/AppShell";
import { notePath, readRoute, writeRoute, type AppRoute } from "./app/routes";
import { MaterialFlow } from "./features/material-flow/MaterialFlow";
import { StateView } from "./ui/StateView";
import { AccountPage } from "./features/account/AccountPage";

type SessionState =
  | { status: "starting" }
  | { status: "signed-out" }
  | { status: "ready"; identity: LearnerIdentity; api: StudydyApiClient }
  | { status: "failed"; message: string; logoutPending: boolean };

const onAccountPath = () => ["/login", "/register"].includes(window.location.pathname);

// 登入／註冊頁本身不是登入後要回去的頁面。
const startRoute = (): AppRoute =>
  onAccountPath() ? { name: "home" } : readRoute(window.location.pathname).route;

/** 跟著網址（含上一頁／下一頁）更新目前頁面。 */
function useAppRoute() {
  const [route, setRoute] = useState<AppRoute>(startRoute);
  useEffect(() => {
    const readLocation = () => {
      if (onAccountPath()) {
        setRoute({ name: "home" });
        return;
      }
      const next = readRoute(window.location.pathname);
      // 非正式寫法（例如結尾斜線）改寫成正式網址（writeRoute 會再觸發一次 popstate）；
      // 對不到任何頁面時保留原網址並顯示「找不到」頁，不無聲導回首頁。
      if (!next.isCanonical && next.route.name !== "not-found") {
        writeRoute(next.route, true);
        return;
      }
      notePath(window.location.pathname);
      setRoute(next.route);
    };
    readLocation();
    window.addEventListener("popstate", readLocation);
    return () => window.removeEventListener("popstate", readLocation);
  }, []);
  return route;
}

export default function App() {
  const loginDestination = useRef<AppRoute>(startRoute());
  const [session, setSession] = useState<SessionState>({ status: "starting" });
  // 登入前的公開設定使用獨立 client，避免登出清理中斷請求。
  const [publicClient] = useState(() => new StudydyApiClient());
  const currentClient = useRef<StudydyApiClient | null>(null);
  const clientVersion = useRef(0);
  const channel = useRef<BroadcastChannel | null>(null);

  // 先撤下私人畫面並取消舊用戶端請求，避免登出或切換帳號後，遲到的回應把舊資料放回畫面。
  const clearPrivateView = useCallback((forgetHint = true) => {
    if (forgetHint) saveSessionHint(null);
    currentClient.current?.invalidate();
    currentClient.current = null;
    setSession({ status: "signed-out" });
    if (!onAccountPath()) {
      window.history.replaceState(null, "", "/login");
      window.dispatchEvent(new PopStateEvent("popstate"));
    }
  }, []);

  const newClient = useCallback(() => {
    currentClient.current?.invalidate();
    const api = new StudydyApiClient();
    clientVersion.current += 1;
    currentClient.current = api;
    api.onSessionExpired = () => {
      if (currentClient.current !== api) return;
      // 登入過期時把當下頁面記成登入後的目的地（登出另有自己的目的地）。
      if (!onAccountPath())
        loginDestination.current = readRoute(window.location.pathname).route;
      clearPrivateView();
    };
    return api;
  }, [clearPrivateView]);

  const startSession = useCallback(() => {
    setSession({ status: "starting" });
    const api = newClient();
    // 提示只讓介面提早掛載，實際的私人資料請求仍由伺服器核對登入與帳號權限。
    const remembered = readSessionHint();
    if (remembered) {
      if (onAccountPath())
        writeRoute({ name: "home" }, true);
      setSession({ status: "ready", identity: remembered, api });
      return;
    }
    void api.ensureSession().then(
      (identity) => {
        if (currentClient.current === api) {
          if (onAccountPath())
            writeRoute({ name: "home" }, true);
          saveSessionHint(identity);
          setSession({ status: "ready", identity, api });
        }
      },
      (error) => {
        if (currentClient.current !== api) return;
        if (error instanceof ApiClientError && error.reasonCode === "SESSION_REQUIRED")
          clearPrivateView();
        else setSession({ status: "failed", message: errorMessage(error), logoutPending: false });
      },
    );
  }, [newClient, clearPrivateView]);

  const logout = async () => {
    loginDestination.current = { name: "home" };
    clearPrivateView();
    setSession({ status: "starting" });
    channel.current?.postMessage("identity-changed");
    const api = newClient();
    try {
      await api.logout();
      if (currentClient.current !== api) return;
      setSession({ status: "signed-out" });
    } catch (error) {
      if (currentClient.current !== api) return;
      setSession({
        status: "failed",
        message: `登出尚未完成。${errorMessage(error)}`,
        logoutPending: true,
      });
    }
  };

  useEffect(() => {
    startSession();
    channel.current = new BroadcastChannel("studydy-account");
    channel.current.onmessage = () => clearPrivateView(false);
    const restorePage = (event: PageTransitionEvent) => {
      if (event.persisted) startSession();
    };
    window.addEventListener("pageshow", restorePage);
    return () => {
      currentClient.current?.invalidate();
      channel.current?.close();
      window.removeEventListener("pageshow", restorePage);
    };
  }, [startSession, clearPrivateView]);
  // 排在登入 effect 之後呼叫，維持兩個 effect 原本的執行順序。
  const route = useAppRoute();

  const signIn = async (action: "login" | "register", email: string, password: string) => {
    const api = newClient();
    let identity: LearnerIdentity;
    try {
      identity = await api.authenticate(action, email, password);
    } catch (error) {
      if (currentClient.current !== api) return;
      throw error;
    }
    if (currentClient.current !== api) return;
    writeRoute(loginDestination.current, true);
    channel.current?.postMessage("identity-changed");
    saveSessionHint(identity);
    setSession({ status: "ready", identity, api });
  };

  if (session.status !== "ready") {
    const mode = window.location.pathname === "/register" ? "register" : "login";
    if (
      onAccountPath() ||
      session.status === "signed-out"
    )
      return (
        <AccountPage
          key={mode}
          apiClient={publicClient}
          mode={mode}
          sessionNotice={
            session.status === "failed" && session.logoutPending ? (
              <div role="alert">
                <p>{session.message}</p>
                <button type="button" onClick={() => void logout()}>
                  再試一次
                </button>
              </div>
            ) : undefined
          }
          authenticate={signIn}
        />
      );
    return (
      <AppShell route={route}>
        {session.status === "starting" ? (
          <p className="app-loading" role="status">
            正在載入…
          </p>
        ) : (
          <StateView
            action={
              <button
                className="primary-button"
                type="button"
                onClick={() => (session.logoutPending ? void logout() : startSession())}
              >
                再試一次
              </button>
            }
            description={session.message}
            title="暫時無法完成"
            tone="failure"
          />
        )}
      </AppShell>
    );
  }
  return (
    <AppShell route={route} apiClient={session.api} learnerId={session.identity.learner_id}>
      <MaterialFlow
        key={`${session.identity.learner_id}/${clientVersion.current}`}
        learnerId={session.identity.learner_id}
        apiClient={session.api}
        route={route}
        onLogout={() => void logout()}
      />
    </AppShell>
  );
}
