import { translate } from "../../lib/i18n";

interface ProfileInit {
  otpEnabled: boolean;
}

interface ProfileData {
  tab: string;
  otpEnabled: boolean;
  showQr: boolean;
  qrSvg: string;
  otpSecret: string;
  otpCode: string;
  loading: boolean;
  newPassword: string;
  confirmPassword: string;

  saveProfile(form: HTMLFormElement): Promise<void>;
  saveUsername(form: HTMLFormElement): Promise<void>;
  savePassword(form: HTMLFormElement): Promise<void>;
  saveTheme(value: string): Promise<void>;
  saveLocale(value: string): Promise<void>;
  disableOtp(form: HTMLFormElement): Promise<void>;
  setupOtp(): Promise<void>;
  confirmOtp(): Promise<void>;
  cancelOtp(): void;
  copySecret(): Promise<void>;
  checkPasswordMatch(el: HTMLInputElement | null): void;
}

async function api(
  method: string,
  url: string,
  body?: Record<string, unknown>,
): Promise<Response> {
  return fetch(url, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": getCsrfToken(),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
}

function formData(form: HTMLFormElement): Record<string, string> {
  const out: Record<string, string> = {};
  new FormData(form).forEach((value, key) => {
    out[key] = String(value);
  });
  return out;
}

async function errorDetail(res: Response): Promise<string> {
  const err = await res.json().catch(() => ({}));
  if (Array.isArray(err.detail))
    return (
      err.detail[0]?.msg ||
      translate(
        "scripts.pages.settings.profile.validation_error",
        "Validation error",
      )
    );
  return (
    err.detail ||
    translate(
      "scripts.pages.settings.profile.generic_error",
      "An error occurred",
    )
  );
}

function profileData(init: ProfileInit): ProfileData {
  return {
    tab: "datos",
    otpEnabled: init?.otpEnabled ?? false,
    showQr: false,
    qrSvg: "",
    otpSecret: "",
    otpCode: "",
    loading: false,
    newPassword: "",
    confirmPassword: "",

    async saveProfile(form) {
      const data = formData(form);
      this.loading = true;
      try {
        const res = await api("PUT", "/api/v1/users/me", {
          full_name: data.full_name,
          email: data.email,
        });
        notify(
          res.ok ? "success" : "error",
          res.ok ? "Perfil actualizado" : await errorDetail(res),
        );
      } finally {
        this.loading = false;
      }
    },

    async saveUsername(form) {
      if (
        !confirm(
          translate(
            "scripts.pages.settings.profile.username_change_confirm",
            "Changing your username will sign you out. Continue?",
          ),
        )
      ) {
        return;
      }
      const data = formData(form);
      this.loading = true;
      try {
        const res = await api("PUT", "/api/v1/users/me/username", {
          username: data.username,
        });
        if (res.ok) {
          notify(
            "success",
            translate(
              "scripts.pages.settings.profile.username_updated",
              "Username updated. Signing out...",
            ),
          );
          setTimeout(() => {
            window.location.href = "/sign-in";
          }, 1500);
        } else {
          notify("error", await errorDetail(res));
        }
      } finally {
        this.loading = false;
      }
    },

    async savePassword(form) {
      const data = formData(form);
      this.loading = true;
      try {
        const res = await api("PUT", "/api/v1/users/me/password", {
          current_password: data.current_password,
          new_password: data.new_password,
        });
        if (res.ok) {
          form.reset();
          this.newPassword = "";
          this.confirmPassword = "";
          notify(
            "success",
            translate(
              "scripts.pages.settings.profile.password_updated",
              "Password updated",
            ),
          );
        } else {
          notify("error", await errorDetail(res));
        }
      } finally {
        this.loading = false;
      }
    },

    async saveTheme(value) {
      const res = await api("PUT", "/api/v1/users/me/theme", { value });
      if (res.ok) {
        document.documentElement.setAttribute("data-theme", value);
        notify(
          "success",
          translate(
            "scripts.pages.settings.profile.theme_updated",
            "Theme updated",
          ),
        );
      } else {
        notify("error", await errorDetail(res));
      }
    },

    async saveLocale(value) {
      const res = await api("PUT", "/api/v1/users/me/locale", { value });
      notify(
        res.ok ? "success" : "error",
        res.ok
          ? translate(
              "scripts.pages.settings.profile.language_updated",
              "Language updated",
            )
          : await errorDetail(res),
      );
    },

    async disableOtp(form) {
      if (
        !confirm(
          translate(
            "scripts.pages.settings.profile.disable_2fa_confirm",
            "Disable two-factor authentication?",
          ),
        )
      )
        return;
      const data = formData(form);
      this.loading = true;
      try {
        const res = await api("DELETE", "/api/v1/users/me/2fa", {
          password: data.password,
        });
        if (res.ok) {
          this.otpEnabled = false;
          form.reset();
          notify(
            "success",
            translate(
              "scripts.pages.settings.profile.2fa_disabled",
              "Two-factor authentication disabled",
            ),
          );
        } else {
          notify("error", await errorDetail(res));
        }
      } finally {
        this.loading = false;
      }
    },

    async setupOtp() {
      this.loading = true;
      try {
        const res = await api("POST", "/api/v1/users/me/2fa/setup");
        if (res.ok) {
          const data = await res.json();
          this.qrSvg = data.qr_svg;
          this.otpSecret = data.secret;
          this.showQr = true;
          setTimeout(() => (window as any).lucide?.createIcons(), 0);
        } else {
          notify("error", await errorDetail(res));
        }
      } finally {
        this.loading = false;
      }
    },

    async confirmOtp() {
      this.loading = true;
      try {
        const res = await api("POST", "/api/v1/users/me/2fa/confirm", {
          code: this.otpCode,
        });
        if (res.ok) {
          this.otpEnabled = true;
          this.showQr = false;
          this.otpCode = "";
          notify(
            "success",
            translate(
              "scripts.pages.settings.profile.2fa_enabled",
              "Two-factor authentication enabled",
            ),
          );
        } else {
          notify("error", await errorDetail(res));
        }
      } finally {
        this.loading = false;
      }
    },

    cancelOtp() {
      this.showQr = false;
      this.otpCode = "";
      this.qrSvg = "";
      this.otpSecret = "";
    },

    async copySecret() {
      try {
        await navigator.clipboard.writeText(this.otpSecret);
        notify(
          "success",
          translate(
            "scripts.pages.settings.profile.secret_copied",
            "Secret copied to clipboard",
          ),
        );
      } catch {
        notify(
          "error",
          translate(
            "scripts.pages.settings.profile.secret_copy_failed",
            "Could not copy the secret",
          ),
        );
      }
    },

    checkPasswordMatch(el: HTMLInputElement | null) {
      if (!el) return;
      el.setCustomValidity(
        el.value !== this.newPassword
          ? translate(
              "scripts.pages.settings.profile.passwords_mismatch",
              "Passwords do not match",
            )
          : "",
      );
    },
  };
}

function getCsrfToken(): string {
  return (
    document
      .querySelector('meta[name="csrf-token"]')
      ?.getAttribute("content") || ""
  );
}

function notify(variant: string, message: string) {
  window.dispatchEvent(
    new CustomEvent("notify", {
      detail: {
        variant: variant === "error" ? "danger" : variant,
        title:
          variant === "error"
            ? translate("scripts.pages.settings.profile.error_title", "Error")
            : translate(
                "scripts.pages.settings.profile.success_title",
                "Success",
              ),
        message,
      },
      bubbles: true,
      composed: true,
    }),
  );
}

document.addEventListener("alpine:init", () => {
  window.Alpine.data("profileData", profileData);
});
