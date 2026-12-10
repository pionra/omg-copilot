import type { Metadata } from "next";
import "./globals.css";
import AppNav from "../components/AppNav";

export const metadata: Metadata = { title: "OMG 코파일럿", description: "중계 일정 코파일럿" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="ko"><body><AppNav />{children}</body></html>;
}
