"use client";
import { Suspense, useState, type FormEvent } from "react";
import { useSearchParams } from "next/navigation";
import { LogIn, Mail } from "lucide-react";
import { PortalShell } from "@/components/portal/portal-shell";
import { Button, Input } from "@/components/ui/primitives";

function PortalLoginForm() {
  const params = useSearchParams();
  const token = params.get("token");
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState("");
  const [devLinks, setDevLinks] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(
    params.get("error") === "unavailable"
      ? "ระบบไม่พร้อมชั่วคราว กรุณาเปิดลิงก์เดิมอีกครั้งภายหลัง"
      : params.get("error")
        ? "ลิงก์หมดอายุหรือถูกใช้ไปแล้ว กรุณาขอลิงก์ใหม่"
        : "",
  );
  async function request(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setSent("");
    setDevLinks([]);
    try {
      const response = await fetch("/api/portal/auth/link", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email }),
      });
      const data = await response.json();
      if (!response.ok)
        throw new Error(data.detail || "ส่งลิงก์ไม่สำเร็จ กรุณาลองใหม่");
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
              กดปุ่มด้านล่างเพื่อเข้าดูเคสตามสิทธิ์ของคุณ
              ลิงก์นี้ใช้ได้ครั้งเดียว
            </p>
            <input type="hidden" name="token" value={token} />
            <Button type="submit" variant="primary">
              <LogIn size={16} aria-hidden /> เข้าสู่ระบบ
            </Button>
          </form>
        ) : (
          <form onSubmit={request} className="grid gap-4">
            <h1>เข้าสู่ศูนย์ช่วยเหลือลูกค้า</h1>
            <p className="text-muted">
              กรอกอีเมลที่ลงทะเบียนไว้ เราจะส่งลิงก์เข้าสู่ระบบให้
              ไม่ต้องใช้รหัสผ่าน
            </p>
            <p className="field-hint">
              หลังเข้าสู่ระบบ คุณจะเห็นเคสและผลิตภัณฑ์ที่มีสิทธิ์ใช้งาน
              หากใช้หลายผลิตภัณฑ์ สามารถเลือกดูได้ใน Portal เดียว
            </p>
            <label className="grid gap-1">
              อีเมล
              <Input
                type="email"
                required
                autoComplete="email"
                maxLength={255}
                value={email}
                onChange={setEmail}
                placeholder="name@organization.ac.th"
              />
            </label>
            {error && (
              <p role="alert" className="form-error">
                {error}
              </p>
            )}
            {sent && (
              <p role="status" className="form-message flex items-center gap-2">
                <Mail size={16} aria-hidden />
                {sent}
              </p>
            )}
            {devLinks.length > 0 && (
              <p className="field-hint">
                โหมดพัฒนา (ยังไม่ได้ตั้งค่าอีเมล):{" "}
                {devLinks.map((link) => (
                  <a
                    key={link}
                    className="text-link"
                    href={new URL(link).pathname + new URL(link).search}
                  >
                    เปิดลิงก์เข้าสู่ระบบ
                  </a>
                ))}
              </p>
            )}
            <Button type="submit" variant="primary" disabled={busy}>
              {busy ? "กำลังส่ง…" : "ส่งลิงก์เข้าสู่ระบบ"}
            </Button>
            <p className="field-hint">
              ลิงก์ใช้ได้ครั้งเดียวภายใน 15 นาที
              โปรดตรวจสอบจดหมายขยะหากไม่ได้รับอีเมล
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
