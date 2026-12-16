/**
 * 提供登入與註冊介面。
 *
 * 主要內容：帳號表單、欄位提示、提交失敗與登出重試提示。
 * 關係：由 App 傳入帳號操作與目前模式，搭配首頁的島嶼插畫。
 * 流程位置：帳號輸入 → AccountPage → App 驗證並導覽。
 */

import { useEffect, useRef, useState } from "react";
import { type StudydyApiClient, ApiClientError, errorMessage } from "../../api/client";
import { Icon } from "../../ui/Icon";
import { IslandArt } from "../../ui/art/Island";
import "./styles.css";

type Mode = "login" | "register";

/** 頁面沿用全站的天空底色與品牌膠囊；左側是首頁群島地圖的海面、島嶼與吉祥物。 */
function AccountFrame({ mode, children }: { mode: Mode; children: React.ReactNode }) {
  const isRegister = mode === "register";
  return (
    <main className="auth-page">
      <div className="auth-brand">
        <img src="/assets/studydy/brand-idle.png" alt="" />
        <span>Studydy 一點就通</span>
      </div>
      <section
        className={`auth-card is-${mode}`}
        aria-label={isRegister ? "註冊 Studydy" : "登入 Studydy"}
      >
        <aside className="auth-illustration" aria-label="Studydy 學習夥伴">
          <h2>{isRegister ? "開始你的學習之旅" : "歡迎回來！"}</h2>
          <p>{isRegister ? "每份教材都會長成一座知識島" : "你的學習群島還在等你"}</p>
          <ul className="auth-features">
            <li><span aria-hidden="true">1</span>上傳教材，自動整理成知識地圖</li>
            <li><span aria-hidden="true">2</span>一站一站學，交卷後馬上看解析</li>
            <li><span aria-hidden="true">3</span>翻卡片、聽 Podcast，隨時複習</li>
          </ul>
          <span className="auth-island" aria-hidden="true"><IslandArt palette="meadow" landmarks /></span>
          <img
            className="auth-mascot"
            alt={isRegister ? "Studydy 歡迎你開始學習" : "Studydy 正在閱讀書本"}
            src={
              isRegister
                ? "/assets/Studydy_角色素材/歡迎/welcome_present.png"
                : "/assets/Studydy_角色素材/鼓勵/小於60_/LT60.png"
            }
          />
        </aside>
        <div className="auth-form-panel">{children}</div>
      </section>
    </main>
  );
}

type FieldName = "email" | "password" | "confirm-password";
type FieldErrors = Partial<Record<FieldName, string>>;
const fieldOrder: FieldName[] = ["email", "password", "confirm-password"];

function getField(form: HTMLFormElement, name: FieldName): HTMLInputElement {
  return form.elements.namedItem(name) as HTMLInputElement;
}

function validateFields(
  form: HTMLFormElement,
  isRegister: boolean,
  rejectedEmail: string | null,
): FieldErrors {
  const errors: FieldErrors = {};
  const email = getField(form, "email");
  const password = getField(form, "password");
  if (!email.value.trim()) errors.email = "請輸入 Email。";
  else if (
    email.validity.typeMismatch ||
    email.value.length > email.maxLength ||
    email.value.trim() === rejectedEmail
  )
    errors.email = "請輸入有效的 Email 格式。";
  if (!password.value) errors.password = "請輸入密碼。";
  else if (password.value.length < password.minLength) errors.password = "密碼至少 15 個字元。";
  else if (password.value.length > password.maxLength)
    errors.password = "密碼不可超過 128 個字元。";
  if (isRegister) {
    const confirm = getField(form, "confirm-password");
    if (!confirm.value) errors["confirm-password"] = "請再次輸入密碼。";
    else if (confirm.value !== password.value)
      errors["confirm-password"] = "兩次輸入的密碼不一致，請再確認。";
  }
  return errors;
}

function PasswordField({
  name,
  label,
  placeholder,
  isRegister,
  disabled,
  error,
}: {
  name: "password" | "confirm-password";
  label: string;
  placeholder: string;
  isRegister: boolean;
  disabled: boolean;
  error?: string;
}) {
  const [visible, setVisible] = useState(false);
  const isConfirmation = name === "confirm-password";
  const describedBy =
    [isRegister && !isConfirmation ? "password-hint" : null, error ? `${name}-error` : null]
      .filter(Boolean)
      .join(" ") || undefined;
  return (
    <div className="auth-field">
      <label htmlFor={name}>{label}</label>
      <div className="auth-input-wrap">
        <Icon name="lock" size={18} />
        <input
          id={name}
          name={name}
          type={visible ? "text" : "password"}
          placeholder={placeholder}
          required
          minLength={15}
          maxLength={128}
          autoComplete={isRegister ? "new-password" : "current-password"}
          disabled={disabled}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
        />
        <button
          type="button"
          className="auth-eye"
          aria-label={`${visible ? "隱藏" : "顯示"}${isConfirmation ? "確認密碼" : "密碼"}`}
          aria-pressed={visible}
          disabled={disabled}
          onClick={() => setVisible((value) => !value)}
        >
          <Icon name={visible ? "eye-off" : "eye"} size={18} />
        </button>
      </div>
      {isRegister && !isConfirmation && <small id="password-hint">密碼至少 15 個字元</small>}
      {error && (
        <p className="auth-field-error" id={`${name}-error`}>
          {error}
        </p>
      )}
    </div>
  );
}

/** 登入／註冊表單的驗證、送出與錯誤狀態；重複送出由 submitting 擋下。 */
function useAccountForm(mode: Mode, authenticate: (mode: Mode, email: string, password: string) => Promise<void>) {
  const isRegister = mode === "register";
  const [busy, setBusy] = useState(false);
  const submitting = useRef(false);
  const rejectedEmail = useRef<string | null>(null);
  const pendingEmailFocus = useRef<HTMLInputElement | null>(null);
  const [submitError, setSubmitError] = useState("");
  const [attempted, setAttempted] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});

  // 下一幀欄位仍可能停用。等錯誤顯示且欄位恢復可用後，只在伺服器拒絕時移回焦點。
  useEffect(() => {
    if (busy || !errors.email || !pendingEmailFocus.current) return;
    pendingEmailFocus.current.focus();
    pendingEmailFocus.current = null;
  }, [busy, errors.email]);

  async function handleSubmit(event: React.SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current) return;
    const form = event.currentTarget;
    const nextErrors = validateFields(form, isRegister, rejectedEmail.current);
    setAttempted(true);
    setErrors(nextErrors);
    setSubmitError("");
    const firstInvalid = fieldOrder.find((name) => nextErrors[name]);
    if (firstInvalid) {
      getField(form, firstInvalid).focus();
      return;
    }
    const email = getField(form, "email").value.trim();
    const password = getField(form, "password").value;
    submitting.current = true;
    setBusy(true);
    try {
      await authenticate(mode, email, password);
    } catch (error) {
      if (error instanceof ApiClientError && error.reasonCode === "INVALID_EMAIL") {
        rejectedEmail.current = email;
        pendingEmailFocus.current = getField(form, "email");
        setErrors({ email: "請輸入有效的 Email 格式。" });
      } else setSubmitError(errorMessage(error));
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  const handleInput = (event: React.FormEvent<HTMLFormElement>) => {
    if (attempted)
      setErrors(validateFields(event.currentTarget, isRegister, rejectedEmail.current));
    setSubmitError("");
  };
  return { busy, submitError, errors, handleSubmit, handleInput };
}

export function AccountPage({
  apiClient,
  mode,
  authenticate,
  sessionNotice,
}: {
  apiClient: StudydyApiClient;
  sessionNotice?: React.ReactNode;
  mode: Mode;
  authenticate: (mode: Mode, email: string, password: string) => Promise<void>;
}) {
  const { busy, submitError, errors, handleSubmit, handleInput } = useAccountForm(mode, authenticate);
  const isRegister = mode === "register";
  const [demo, setDemo] = useState<{ email: string; password: string } | null>(null);
  useEffect(() => {
    if (isRegister) return;
    let active = true;
    // 展示設定讀取失敗時，登入表單仍可正常使用。
    void apiClient.getPublicConfig().then(
      (config) => { if (active) setDemo(config.demo_login ?? null); },
      () => { if (active) setDemo(null); },
    );
    return () => { active = false; };
  }, [apiClient, isRegister]);
  return (
    <AccountFrame mode={mode}>
      <nav className="auth-tabs" aria-label="登入或註冊">
        <a href="/login" aria-current={isRegister ? undefined : "page"}>登入</a>
        <a href="/register" aria-current={isRegister ? "page" : undefined}>註冊</a>
      </nav>
      <h1>{isRegister ? "建立新帳戶" : "登入你的帳戶"}</h1>
      <p className="auth-lead">{isRegister ? "建立帳戶後，就能上傳第一份教材。" : "用註冊時的 Email 與密碼登入。"}</p>
      {!isRegister && demo && (
        <section className="auth-footer" aria-label="展示帳密">
          <strong>展示帳密</strong>
          <p className="auth-switch">Email：{demo.email}</p>
          <p className="auth-switch">密碼：{demo.password}</p>
        </section>
      )}
      {sessionNotice}
      <form
        className="auth-form"
        noValidate
        onInput={handleInput}
        onSubmit={handleSubmit}
      >
        <div className="auth-field">
          <label htmlFor="email">Email</label>
          <div className="auth-input-wrap">
            <Icon name="user" size={18} />
            <input
              type="email"
              id="email"
              name="email"
              autoComplete="username"
              placeholder="請輸入 Email"
              required
              maxLength={254}
              disabled={busy}
              aria-invalid={errors.email ? true : undefined}
              aria-describedby={errors.email ? "email-error" : undefined}
            />
          </div>
          {errors.email && (
            <p className="auth-field-error" id="email-error">
              {errors.email}
            </p>
          )}
        </div>
        <PasswordField
          name="password"
          label="密碼"
          placeholder={isRegister ? "請設定密碼" : "請輸入密碼"}
          isRegister={isRegister}
          disabled={busy}
          error={errors.password}
        />
        {isRegister && (
          <PasswordField
            name="confirm-password"
            label="確認密碼"
            placeholder="請再次輸入密碼"
            isRegister
            disabled={busy}
            error={errors["confirm-password"]}
          />
        )}
        {submitError && (
          <p className="auth-error" role="alert">
            {submitError}
          </p>
        )}
        <button className="primary-button auth-submit" disabled={busy} type="submit">
          {busy ? "處理中…" : isRegister ? "註冊" : "登入"}
        </button>
      </form>
      <div className="auth-footer">
        <p className="auth-switch">
          {isRegister ? "已經有帳戶？" : "還沒有帳戶？"}{" "}
          <a href={isRegister ? "/login" : "/register"}>{isRegister ? "立即登入" : "立即註冊"}</a>
        </p>
        {/* 目前沒有寄信服務，無法自助重設密碼。 */}
        {!isRegister && <p className="auth-forgot">忘記密碼？目前無法自行重設，請聯絡管理者協助。</p>}
      </div>
    </AccountFrame>
  );
}
