"use client";
import { Notifications } from "@/components/routing/notifications";
import { ROLE_NAMES } from "@/components/layout/sidebar";
import { ChevronsRight, ChevronRight, LogOut } from "lucide-react";
import { useSession } from "@/components/providers/session-provider";
import { Button } from "@/components/ui/primitives";
export function TopBar({
  title,
  onOpenSidebar,
}: {
  title: string;
  onOpenSidebar: () => void;
}) {
  const { session, signOut } = useSession();
  return (
    <header className="top-bar">
      <div className="breadcrumb">
        {/* Shown only while the sidebar is hidden (collapsed on desktop, or on
            small screens); the sidebar's own button closes it. */}
        <button
          type="button"
          className="sidebar-collapse sidebar-reopen"
          aria-label="แสดงเมนู"
          onClick={onOpenSidebar}
        >
          <ChevronsRight size={18} />
        </button>
        <span>หน้าหลัก</span>
        <ChevronRight size={12} />
        <strong>{title}</strong>
      </div>
      <div className="topbar-right">
        <Notifications />
        <span className="topbar-divider" />
        <div className="user-menu">
          <span className="avatar avatar-square">
            {session?.username.slice(0, 2).toUpperCase()}
          </span>
          <div>
            <strong>{session?.username}</strong>
            <small>
              {ROLE_NAMES[session?.role ?? ""] ?? session?.role}
            </small>
          </div>
          <Button
            variant="ghost"
            size="icon"
            aria-label="ออกจากระบบ"
            onClick={signOut}
          >
            <LogOut size={15} />
          </Button>
        </div>
      </div>
    </header>
  );
}
