"use client";
import { Suspense, useEffect, useState, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { LogIn } from "lucide-react";
import { PortalShell } from "@/components/portal/portal-shell";
import { SelectControl } from "@/components/ui/company-fields";
import { Button, Input } from "@/components/ui/primitives";

type Product = { key: string; name: string; ready: boolean };
function LoginForm() {
  const router = useRouter(),
    params = useSearchParams();
  const [products, setProducts] = useState<Product[] | null>(null);
  const [product, setProduct] = useState(params.get("product") || "");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [demoEnabled, setDemoEnabled] = useState(false);
  const [demo, setDemo] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(
    params.has("token") || params.get("error") === "retired"
      ? "ลิงก์อีเมลเดิมไม่ใช้แล้ว กรุณาเข้าสู่ระบบด้วยบัญชีผลิตภัณฑ์"
      : "",
  );
  useEffect(() => {
    let active = true;
    fetch("/api/portal/auth/products", { cache: "no-store" })
      .then(async (response) => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "โหลดผลิตภัณฑ์ไม่ได้");
        if (active) {
          setProducts(data.products);
          setDemoEnabled(data.demo_enabled === true);
          setDemo(data.demo_enabled === true);
        }
      })
      .catch((e: Error) => active && setError(e.message));
    return () => {
      active = false;
    };
  }, []);
  const selected = products?.find((item) => item.key === product);
  const canLogin = !!selected && ((demo && demoEnabled) || selected.ready);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !canLogin) return;
    setBusy(true);
    setError("");
    try {
      const response = await fetch(
        demo ? "/api/portal/auth/demo" : "/api/portal/auth/login",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(
            demo
              ? { product, email: username }
              : { product, username, password },
          ),
        },
      );
      const data = await response.json();
      setPassword("");
      if (!response.ok) throw new Error(data.detail || "เข้าสู่ระบบไม่สำเร็จ");
      router.replace("/portal");
    } catch (e) {
      setPassword("");
      setError(e instanceof Error ? e.message : "เข้าสู่ระบบไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  }
  return (
    <PortalShell public>
      <section className="surface detail-card portal-login">
        <form onSubmit={submit} className="grid gap-4">
          <h1>
            {selected
              ? `ศูนย์ช่วยเหลือ ${selected.name}`
              : "เข้าสู่ศูนย์ช่วยเหลือลูกค้า"}
          </h1>
          {demoEnabled && (
            <div
              className="flex flex-wrap gap-2"
              role="group"
              aria-label="รูปแบบเข้าสู่ระบบ"
            >
              <Button
                type="button"
                variant={demo ? "primary" : "secondary"}
                aria-pressed={demo}
                onClick={() => {
                  setDemo(true);
                  setUsername("");
                  setPassword("");
                  setError("");
                }}
              >
                ทดลอง Demo
              </Button>
              <Button
                type="button"
                variant={!demo ? "primary" : "secondary"}
                aria-pressed={!demo}
                onClick={() => {
                  setDemo(false);
                  setUsername("");
                  setPassword("");
                  setError("");
                }}
              >
                ใช้บัญชี Product
              </Button>
            </div>
          )}
          <p className="text-muted">
            {demo
              ? "เลือกผลิตภัณฑ์ แล้วกรอกอีเมลผู้ติดต่อที่ลงทะเบียนไว้ใน ISMS เพื่อทดลองใช้งาน"
              : "เลือกผลิตภัณฑ์ แล้วเข้าสู่ระบบด้วยชื่อผู้ใช้และรหัสผ่านที่ใช้งานกับผลิตภัณฑ์นั้น"}
          </p>
          {demo && (
            <p className="form-message" role="status">
              โหมด Demo สำหรับพัฒนา — ไม่ได้ตรวจบัญชีกับ Product จริง
              เคสที่สร้างจะบันทึกลงฐานข้อมูลนี้
            </p>
          )}
          <label className="grid gap-1">
            ผลิตภัณฑ์
            <SelectControl
              aria-label="ผลิตภัณฑ์"
              required
              disabled={busy || !products}
              value={selected ? product : ""}
              onValueChange={(value) => {
                setProduct(value);
                setPassword("");
                setUsername("");
                setError("");
              }}
            >
              <option value="">เลือกผลิตภัณฑ์</option>
              {products?.map((item) => (
                <option key={item.key} value={item.key}>
                  {item.name}
                </option>
              ))}
            </SelectControl>
          </label>
          {selected && !selected.ready && !demo && (
            <p className="form-message" role="status">
              การเข้าสู่ระบบ {selected.name} กำลังเตรียมเปิดให้บริการ
            </p>
          )}
          <label className="grid gap-1">
            {demo ? "อีเมลผู้ติดต่อ" : "ชื่อผู้ใช้"}
            <Input
              type={demo ? "email" : "text"}
              autoComplete={demo ? "email" : "username"}
              required
              maxLength={255}
              value={username}
              onChange={setUsername}
              disabled={busy || !canLogin}
            />
          </label>
          {!demo && (
            <label className="grid gap-1">
              รหัสผ่าน
              <Input
                type="password"
                autoComplete="current-password"
                required
                maxLength={1024}
                value={password}
                onChange={setPassword}
                disabled={busy || !canLogin}
              />
            </label>
          )}
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <Button type="submit" variant="primary" disabled={busy || !canLogin}>
            <LogIn size={16} aria-hidden />
            {busy ? "กำลังตรวจสอบ…" : demo ? "ทดลองเข้า Portal" : "เข้าสู่ระบบ"}
          </Button>
          <p className="field-hint">
            {demo
              ? "ใช้ได้เฉพาะอีเมลของผู้ติดต่อที่เปิดใช้งานและองค์กรใช้ผลิตภัณฑ์ที่เลือกอยู่"
              : "ใช้บัญชีเดียวกับผลิตภัณฑ์ ระบบจะตรวจสอบกับผู้ให้บริการก่อนเข้า Portal โดยไม่บันทึกรหัสผ่านไว้ใน ISMS"}
          </p>
        </form>
      </section>
    </PortalShell>
  );
}
export default function PortalLogin() {
  return (
    <Suspense fallback={null}>
      <LoginForm />
    </Suspense>
  );
}
