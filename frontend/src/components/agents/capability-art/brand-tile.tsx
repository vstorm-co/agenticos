import { BrandIcon, type BrandName } from "@/components/icons/brand-icon";

/** The products a capability works in, whose logos it is known by. */
export const CAPABILITY_BRAND: Readonly<Record<string, readonly BrandName[]>> = {
  coding_agent: ["claude_code", "codex"],
  gmail: ["gmail"],
  google_calendar: ["googlecalendar"],
  google_drive: ["gdrive"],
  google_docs: ["gdocs"],
  google_sheets: ["gsheets"],
  google_slides: ["gslides"],
  outlook_mail: ["outlook"],
  outlook_calendar: ["outlookcalendar"],
  microsoft_files: ["onedrive"],
  excel: ["excel"],
  word: ["word"],
  teams: ["microsoftteams"],
  slack: ["slack"],
  odoo_contacts: ["odoo"],
  odoo_crm: ["odoo"],
  odoo_sales: ["odoo"],
  odoo_accounting: ["odoo"],
  odoo_inventory: ["odoo"],
  odoo_projects: ["odoo"],
};

/** The products' logos on white tiles, solid like the object they stand beside. */
export function BrandTiles({ brands }: { brands: readonly BrandName[] }) {
  const side = brands.length > 1 ? 40 : 46;
  const mark = side * 0.76;
  return (
    // Their own colours on white in both themes: a black part follows the text.
    <g className="text-black">
      <ellipse cx="42" cy="100" rx={side / 2} ry="4.5" fill="url(#cap-sh)" />
      {brands.map((brand, index) => {
        const x = 42 - side / 2;
        const y = 92 - side - index * (side + 8);
        return (
          <g key={brand}>
            <rect x={x} y={y + 4} width={side} height={side} rx="12" fill="#c3c7da" />
            <rect x={x} y={y} width={side} height={side} rx="12" fill="#fff" />
            {/* Wider than tall, so a mark that is a word is as large as one that
                is a sign. */}
            <BrandIcon
              name={brand}
              x={42 - mark / 2}
              y={y + side * 0.22}
              width={mark}
              height={side * 0.56}
            />
          </g>
        );
      })}
    </g>
  );
}
