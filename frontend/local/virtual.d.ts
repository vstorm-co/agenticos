declare module "virtual:local-pages" {
  import type { ComponentType, ReactNode } from "react";

  type Load<Props> = () => Promise<{ default: ComponentType<Props> }>;
  export const pages: {
    pattern: string;
    page: Load<{ params: Promise<Record<string, string>> }>;
    layouts: { pattern: string; load: Load<{ children: ReactNode }> }[];
  }[];
}
declare module "virtual:local-fonts.css";
