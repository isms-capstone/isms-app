"use client";
import { Suspense, useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "next/navigation";
import { Mail, LogIn } from "lucide-react";
import { PortalShell } from "@/components/portal/portal-shell";
import { Button, Input } from "@/components/ui/primitives";
import { SelectControl } from "@/components/ui/company-fields";

type LoginOptions = {
  products: { key: string; name: string }[];
  registry_login: boolean;
};

function PortalLoginForm() {
  const params = useSearchParams();
  const token = params.get("token");
  const [options, setOptions] = useState<LoginOptions | null>(null);
  const [product, setProduct] = useState(params.get("product") || "");
  const [email, setEmail] = useState(""),
    [sent, setSent] = useState(""),
    [devLinks, setDevLinks] = useState<string[]>([]),
    [error, setError] = useState(
      params.get("error") === "unavailable"
        ? "ระบบผลิตภัณฑ์ไม่พร้อมชั่วคราว กรุณาเปิดลิงก์เดิมอีกครั้งภายหลัง"
        : params.get("error")
          ? "ลิงก์หมดอายุหรือถูกใช้ไปแล้ว กรุณาขอลิงก์ใหม่"
          : "",
    ),
    [busy, setBusy] = useState(false);

  useEffect(() => {
    if (token) return;
    let active = true;
    fetch("/api/portal/auth/products", { cache: "no-store" })
      .then(async (response) => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "โหลดผลิตภัณฑ์ไม่ได้");
        if (active) setOptions(data);
      })
      .catch((e: Error) => active && setError(e.message));
    return () => {
      active = false;
    };
  }, [token]);
  const selectedProduct = options?.products.find(
    (item) => item.key === product,
  );

  async function request(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/portal/auth/link", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          options?.registry_login ? { email } : { product, login: email },
        ),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "ส่งลิงก์ไม่สำเร็จ");
      setSent(data.message);
      setDevLinks(data.dev_links || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "ส่งลิงก์ไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  }

  return (
    <PortalShell public>
      <section className="surface detail-card portal-login">
        {token ? (
          <form
            method="post"
            action="/portal/login/verify"
            className="grid gap-4"
          >
            <h1>ยืนยันการเข้าสู่ระบบ</h1>
            <p className="text-muted">
              กดปุ่มด้านล่างเพื่อเข้าดูเคสของคุณ ลิงก์นี้ใช้ได้ครั้งเดียว
            </p>
            <input type="hidden" name="token" value={token} />
            <Button type="submit" variant="primary">
              <LogIn size={16} aria-hidden /> เข้าสู่ระบบ
            </Button>
          </form>
        ) : (
          <form onSubmit={request} className="grid gap-4">
            <h1>
              {selectedProduct
                ? `ศูนย์ช่วยเหลือ ${selectedProduct.name}`
                : "ติดตามเคสของคุณ"}
            </h1>
            <p className="text-muted">
              {options?.registry_login
                ? "กรอกอีเมลที่ใช้ติดต่อทีมสนับสนุน เราจะส่งลิงก์เข้าสู่ระบบให้ทางอีเมล ไม่ต้องตั้งรหัสผ่าน"
                : "เลือกผลิตภัณฑ์ แล้วกรอกชื่อผู้ใช้หรืออีเมลของผลิตภัณฑ์นั้น เราจะส่งลิงก์ไปยังอีเมลที่ลงทะเบียนไว้ ไม่ต้องกรอกรหัสผ่าน"}
            </p>
            {options && !options.registry_login && (
              <label className="grid gap-1">
                ผลิตภัณฑ์
                <SelectControl
                  aria-label="ผลิตภัณฑ์"
                  value={selectedProduct ? product : ""}
                  required
                  onValueChange={(value) => {
                    setProduct(value);
                    setSent("");
                    setDevLinks([]);
                  }}
                >
                  <option value="">เลือกผลิตภัณฑ์</option>
                  {options.products.map((item) => (
                    <option key={item.key} value={item.key}>
                      {item.name}
                    </option>
                  ))}
                </SelectControl>
              </label>
            )}
            <label className="grid gap-1">
              {options?.registry_login
                ? "อีเมล"
                : "ชื่อผู้ใช้หรืออีเมลของผลิตภัณฑ์"}
              <Input
                type={options?.registry_login ? "email" : "text"}
                required
                maxLength={255}
                autoComplete="username"
                value={email}
                onChange={setEmail}
                placeholder={
                  options?.registry_login
                    ? "name@organization.ac.th"
                    : "ชื่อผู้ใช้หรืออีเมลที่ลงทะเบียน"
                }
              />
            </label>
            {error && (
              <p className="form-error" role="alert">
                {error}
              </p>
            )}
            {sent ? (
              <p className="form-message flex items-center gap-2" role="status">
                <Mail size={16} aria-hidden /> {sent}
              </p>
            ) : null}
            {devLinks.length > 0 && (
              <p className="field-hint">
                โหมดพัฒนา (ยังไม่ได้ตั้งค่าอีเมล):{" "}
                {devLinks.map((link) => (
                  <a
                    key={link}
                    href={new URL(link).pathname + new URL(link).search}
                    className="text-link"
                  >
                    เปิดลิงก์เข้าสู่ระบบ
                  </a>
                ))}
              </p>
            )}
            <Button
              type="submit"
              variant="primary"
              disabled={
                busy ||
                !options ||
                (!options.registry_login && !selectedProduct)
              }
            >
              {busy ? "กำลังส่ง…" : "ส่งลิงก์เข้าสู่ระบบ"}
            </Button>
            <p className="field-hint">
              ลิงก์ใช้ได้ครั้งเดียวภายใน 15 นาที หากไม่ได้รับอีเมล
              โปรดตรวจสอบจดหมายขยะหรือติดต่อทีมสนับสนุน
            </p>
          </form>
        )}
      </section>
    </PortalShell>
  );
}

export default function PortalLogin() {
  return (
    <Suspense fallback={null}>
      <PortalLoginForm />
    </Suspense>
  );
}
