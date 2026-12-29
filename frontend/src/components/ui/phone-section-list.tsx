import type { LucideIcon } from "lucide-react";

import { PhoneResourceIcon, PhoneResourceRow } from "@/components/ui/phone-resource-row";

export interface PhoneSection {
  id: string;
  label: string;
  /** What is set there now, so most visits end without opening it. */
  said?: string;
  icon: LucideIcon;
}

/** A page's sections as a phone's own settings list them: one row each, saying what is in it. */
export function PhoneSectionList({
  label,
  sections,
  onOpen,
}: {
  label: string;
  sections: readonly PhoneSection[];
  onOpen: (id: string) => void;
}) {
  return (
    <ul aria-label={label} className="space-y-2">
      {sections.map(({ id, label: name, said, icon: Icon }) => (
        <li key={id}>
          <PhoneResourceRow
            name={name}
            subtitle={said}
            onOpen={() => onOpen(id)}
            avatar={
              <PhoneResourceIcon>
                <Icon />
              </PhoneResourceIcon>
            }
          />
        </li>
      ))}
    </ul>
  );
}
