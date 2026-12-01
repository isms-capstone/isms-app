"use client";
import Link from "next/link";
import { Suspense, useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "next/navigation";
import { ArrowLeft, ArrowRight, Layers, Mail, LogIn } from "lucide-react";
import { PortalShell } from "@/components/portal/portal-shell";
import { Button, Input } from "@/components/ui/primitives";

type LoginOptions = {
  products: { key: string; name: string; ready?: boolean }[];
  registry_login: boolean;
};

function PortalLoginForm() {
  const params = useSearchParams();
  const token = params.get("token");
  const product = params.get("product") || "";
  const registry = params.get("registry") === "1";
  const [options, setOptions] = useState<LoginOptions | null>(null);
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState("");
  const [devLinks, setDevLinks] = useState<string[]>([]);
  const [error, setError] = useState(
    params.get("error") === "unavailable"
      ? "ระบบผลิตภัณฑ์ไม่พร้อมชั่วคราว กรุณาเปิดลิงก์เดิมอีกครั้งภายหลัง"
      : params.get("error")
        ? "ลิงก์หมดอายุหรือถูกใช้ไปแล้ว กรุณาขอลิงก์ใหม่"
        : "",
  );
  const [busy, setBusy] = useState(false);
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
  const registryLogin = registry && !!options?.registry_login && !product;
  const canRequest =
    registryLogin || (!!selectedProduct && selectedProduct.ready !== false);

  async function request(event: FormEvent) {
    event.preventDefault();
    if (!canRequest || busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/portal/auth/link", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          registryLogin ? { email } : { product, login: email },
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
      {token ? (
        <section className="surface detail-card portal-login">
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
        </section>
      ) : !product && !registry ? (
        <section className="surface detail-card grid gap-6">
          <div className="grid gap-2">
            <p className="text-primary font-semibold">
              ศูนย์ช่วยเหลือลูกค้า Deverhood HT
            </p>
            <h1>เลือกผลิตภัณฑ์ที่ต้องการความช่วยเหลือ</h1>
            <p className="text-muted">
              เข้า Portal ของผลิตภัณฑ์ เพื่อแจ้งปัญหาและติดตามเคสของคุณ
            </p>
          </div>
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          {!options && !error && <p role="status">กำลังโหลดผลิตภัณฑ์…</p>}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {options?.products.map((item) => (
              <Link
                key={item.key}
                href={`/portal/login?product=${encodeURIComponent(item.key)}`}
                className="surface detail-card grid gap-4 hover:border-blue-500 focus-visible:outline-2 focus-visible:outline-blue-500"
                aria-label={`เปิด Portal ${item.name}`}
              >
                <Layers size={28} className="text-primary" aria-hidden />
                <h2>{item.name}</h2>
                <p className="text-muted">
                  แจ้งปัญหา · ติดตามเคส · ดูการตอบกลับ
                </p>
                <span className="field-hint">
                  {item.ready === false
                    ? "กำลังเตรียมเปิดให้บริการ"
                    : "พร้อมเข้าใช้งาน"}
                </span>
                <span className="text-link flex items-center gap-2">
                  เข้าสู่หน้า {item.name} <ArrowRight size={16} aria-hidden />
                </span>
              </Link>
            ))}
          </div>
          {options && !options.products.length && (
            <p>ยังไม่มีผลิตภัณฑ์เปิดให้บริการ กรุณาติดต่อทีมสนับสนุน</p>
          )}
          {options?.registry_login && (
            <p className="field-hint">
              สำหรับผู้ติดต่อที่ลงทะเบียนไว้แล้ว:{" "}
              <Link className="text-link" href="/portal/login?registry=1">
                เข้า Portal รวมด้วยอีเมล
              </Link>
            </p>
          )}
        </section>
      ) : (
        <section className="surface detail-card portal-login grid gap-4">
          <Link
            href="/portal/login"
            className="text-link flex items-center gap-2"
          >
            <ArrowLeft size={16} aria-hidden /> เลือกผลิตภัณฑ์อื่น
          </Link>
          <h1>
            {selectedProduct
              ? `ศูนย์ช่วยเหลือ ${selectedProduct.name}`
              : registryLogin
                ? "Portal รวมสำหรับผู้ติดต่อ"
                : "ศูนย์ช่วยเหลือลูกค้า"}
          </h1>
          {!options && !error && <p role="status">กำลังโหลด…</p>}
          {options && !selectedProduct && !registryLogin && (
            <p role="alert" className="form-error">
              ไม่พบผลิตภัณฑ์นี้หรือยังไม่เปิดให้บริการ
              กรุณาเลือกผลิตภัณฑ์อีกครั้ง
            </p>
          )}
          {selectedProduct?.ready === false && (
            <div className="grid gap-4">
              <p className="form-message" role="status">
                Portal {selectedProduct.name} กำลังเตรียมเปิดให้บริการ
              </p>
              <p className="text-muted">
                หน้านี้เตรียมไว้สำหรับลูกค้า {selectedProduct.name}{" "}
                เพื่อแจ้งปัญหาและติดตามเคส เมื่อเปิดให้บริการ
                คุณจะยืนยันตัวตนผ่านอีเมลที่ลงทะเบียนกับผลิตภัณฑ์นี้
              </p>
              <div className="grid gap-2">
                <strong>บริการที่จะใช้งานได้</strong>
                <span>แจ้งปัญหาใหม่</span>
                <span>ติดตามสถานะเคสของคุณ</span>
                <span>อ่านข้อความตอบกลับจากทีมสนับสนุน</span>
              </div>
            </div>
          )}
          <form onSubmit={request} className="grid gap-4">
            <p className="text-muted">
              {registryLogin
                ? "ใช้อีเมลผู้ติดต่อที่ลงทะเบียนไว้เพื่อดูเคสใน Portal รวม"
                : "กรอกชื่อผู้ใช้หรืออีเมลของผลิตภัณฑ์นี้ เราจะส่งลิงก์เข้าสู่ระบบไปยังอีเมลที่ลงทะเบียนไว้ ไม่ต้องกรอกรหัสผ่าน"}
            </p>
            <label className="grid gap-1">
              {registryLogin ? "อีเมล" : "ชื่อผู้ใช้หรืออีเมลของผลิตภัณฑ์"}
              <Input
                type={registryLogin ? "email" : "text"}
                required
                maxLength={255}
                autoComplete="username"
                value={email}
                onChange={setEmail}
                disabled={!canRequest}
                placeholder={
                  registryLogin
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
            {sent && (
              <p className="form-message flex items-center gap-2" role="status">
                <Mail size={16} aria-hidden /> {sent}
              </p>
            )}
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
              disabled={busy || !canRequest}
            >
              {busy ? "กำลังส่ง…" : "ส่งลิงก์เข้าสู่ระบบ"}
            </Button>
            <p className="field-hint">ลิงก์ใช้ได้ครั้งเดียวภายใน 15 นาที</p>
          </form>
        </section>
      )}
    </PortalShell>
  );
}

function LoginWithRouteKey() {
  const params = useSearchParams();
  return <PortalLoginForm key={params.toString()} />;
}

export default function PortalLogin() {
  return (
    <Suspense fallback={null}>
      <LoginWithRouteKey />
    </Suspense>
  );
}
