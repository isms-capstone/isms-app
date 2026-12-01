"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Activity, ClipboardList, LogIn, LogOut, Plus } from "lucide-react";
import { CompanyMark } from "@/components/layout/sidebar";
import { Button, cx } from "@/components/ui/primitives";

export type PortalMe = {
  demo?: boolean;
  name: string;
  organization: string;
  product?: string | null;
  products?: { id: number; name: string }[];
  scope: "own" | "organization";
  systems: { id: number; name: string; product: string }[];
};

/** Fetch a customer portal resource through the server proxy (cookie session). */
export async function portalApi<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const response = await fetch(`/api/portal/self/${path}`, {
    ...init,
    cache: "no-store",
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(
      typeof data?.detail === "string"
        ? data.detail
        : "ระบบขัดข้องชั่วคราว กรุณาลองใหม่",
    ) as Error & { status?: number };
    error.status = response.status;
    throw error;
  }
  return data as T;
}

/** Current customer; sends the visitor to sign-in when the session is missing or expired. */
export function usePortalMe(required = true) {
  const router = useRouter();
  const [me, setMe] = useState<PortalMe | null>(null);
  const load = useCallback(() => {
    portalApi<PortalMe>("me")
      .then(setMe)
      .catch((error: Error & { status?: number }) => {
        if (required && error.status === 401) router.replace("/portal/login");
      });
  }, [router, required]);
  useEffect(() => {
    const timer = setTimeout(load, 0);
    return () => clearTimeout(timer);
  }, [load]);
  return me;
}

export function PortalShell({
  me,
  children,
  public: isPublic = false,
}: {
  me?: PortalMe | null;
  children: ReactNode;
  public?: boolean;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const nav = [
    { href: "/portal", label: "เคสของฉัน", icon: ClipboardList },
    { href: "/portal/new", label: "แจ้งปัญหาใหม่", icon: Plus },
    { href: "/portal/status", label: "สถานะระบบ", icon: Activity },
  ];
  async function logout() {
    await fetch("/api/portal/auth/logout", { method: "POST" }).catch(
      () => null,
    );
    router.replace("/portal/login");
  }
  return (
    <main id="main-content" className="portal-page min-h-screen">
      <header className="portal-top-bar">
        <Link
          href={isPublic && !me ? "/portal/login" : "/portal"}
          className="portal-brand"
        >
          <CompanyMark />
          <span>
            <strong>Deverhood HT</strong>
            <small>
              {me?.product
                ? `ศูนย์ช่วยเหลือ ${me.product}`
                : "ศูนย์ช่วยเหลือลูกค้า"}
            </small>
          </span>
        </Link>
        {!isPublic || me ? (
          <nav aria-label="เมนูศูนย์ช่วยเหลือ" className="portal-nav">
            {nav.map(({ href, label, icon: Icon }) => (
              <Link
                key={href}
                href={href}
                className={cx("portal-nav-item", pathname === href && "active")}
                aria-current={pathname === href ? "page" : undefined}
              >
                <Icon size={16} aria-hidden />
                {label}
              </Link>
            ))}
          </nav>
        ) : (
          <nav aria-label="เมนูศูนย์ช่วยเหลือ" className="portal-nav">
            <Link
              href="/portal/login"
              className={cx(
                "portal-nav-item",
                pathname === "/portal/login" && "active",
              )}
              aria-current={pathname === "/portal/login" ? "page" : undefined}
            >
              <LogIn size={16} aria-hidden /> เข้าสู่ระบบ
            </Link>
            <Link
              href="/portal/status"
              className={cx(
                "portal-nav-item",
                pathname === "/portal/status" && "active",
              )}
              aria-current={pathname === "/portal/status" ? "page" : undefined}
            >
              <Activity size={16} aria-hidden /> สถานะระบบ
            </Link>
          </nav>
        )}
        {me && (
          <div className="portal-account">
            <span>
              <strong>{me.name}</strong>
              <small>{me.organization}</small>
            </span>
            <Button
              variant="ghost"
              size="icon"
              aria-label="ออกจากระบบ"
              onClick={logout}
            >
              <LogOut size={16} />
            </Button>
          </div>
        )}
      </header>
      <div className="portal-content">
        {me?.demo && (
          <p role="status" className="form-message mb-4">
            โหมด Demo สำหรับพัฒนา · ไม่ได้ยืนยันบัญชีกับ Product จริง ·
            เคสที่สร้างจะบันทึกจริง
          </p>
        )}
        {children}
      </div>
    </main>
  );
}
