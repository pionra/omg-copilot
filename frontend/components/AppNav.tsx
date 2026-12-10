"use client";

import { usePathname } from "next/navigation";

// One menu for every screen so the whole demo runs without typing addresses.
// Order follows the demo: board → input test → assistant → queue → settlement → ops → flow.
const LINKS: { href: string; label: string }[] = [
  { href: "/", label: "일정 보드" },
  { href: "/try", label: "일정 입력 테스트" },
  { href: "/assistant", label: "입력 비서" },
  { href: "/queue", label: "확인 필요" },
  { href: "/settlement", label: "정산" },
  { href: "/ops", label: "운영 기록" },
  { href: "/about", label: "전체 흐름" },
];

function isActive(pathname: string, href: string) {
  if (href === "/") return pathname === "/" || pathname.startsWith("/events");
  return pathname === href || pathname.startsWith(`${href}/`);
}

export default function AppNav() {
  const pathname = usePathname() ?? "/";
  // People filling a supplement link only need their form, not the admin menu.
  if (pathname.startsWith("/supplement")) return null;
  return <nav className="app-nav" aria-label="주요 메뉴">
    <a className="app-nav-brand" href="/">OMG 코파일럿</a>
    <ul>{LINKS.map(link => {
      const active = isActive(pathname, link.href);
      return <li key={link.href}><a href={link.href} className={active ? "active" : undefined} aria-current={active ? "page" : undefined}>{link.label}</a></li>;
    })}</ul>
  </nav>;
}
