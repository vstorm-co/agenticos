"use client";

import { useTranslations } from "next-intl";

import {
  Input,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  Textarea,
} from "@/components/ui";
import { APP_TASK_ACCEPT } from "@/lib/app-tasks-api";
import {
  type FieldProblem,
  type FormValue,
  type InputField,
  fieldCaption,
  isFileField,
} from "@/lib/workflows/input-fields";

interface RunFieldProps {
  field: InputField;
  idPrefix?: string;
  value: FormValue | undefined;
  problem: FieldProblem | undefined;
  onChange: (value: FormValue) => void;
  /** Where the form uploads files with the run: what a file field takes them with. */
  onFiles?: (files: File[]) => void;
  /**
   * Name the field's type beside its caption. A number input drops what is not a
   * number as it is typed, so the builder has to know which fields take one.
   */
  showType?: boolean;
}

/**
 * One declared field, as the input its type calls for - in the Run form, and on
 * a Form trigger's public page.
 */
export function RunField({
  field,
  value,
  problem,
  onChange,
  onFiles,
  idPrefix = "run-field",
  showType = false,
}: RunFieldProps) {
  const t = useTranslations("pages.workflows");
  const tw = useTranslations("workflows");
  const id = `${idPrefix}-${field.name}`;
  const caption = fieldCaption(field);
  const text = typeof value === "string" ? value : "";

  if (field.type === "boolean") {
    return (
      <div className="flex items-start justify-between gap-3">
        <div className="space-y-0.5">
          <Label htmlFor={id}>{caption}</Label>
          {field.description !== null && (
            <p className="text-muted-foreground text-xs">{field.description}</p>
          )}
        </div>
        <Switch id={id} checked={value === true} onCheckedChange={onChange} />
      </div>
    );
  }

  if (isFileField(field) && onFiles !== undefined) {
    return (
      <div className="space-y-1.5">
        <Label htmlFor={id} className="flex items-baseline gap-1.5">
          {caption}
          {!field.required && (
            <span className="text-muted-foreground text-xs font-normal">
              {t("startRunOptional")}
            </span>
          )}
        </Label>
        <Input
          id={id}
          type="file"
          multiple={field.type === "files"}
          accept={APP_TASK_ACCEPT}
          aria-invalid={problem !== undefined}
          aria-describedby={`${id}-hint`}
          onChange={(event) => onFiles(Array.from(event.target.files ?? []))}
        />
        <p id={`${id}-hint`} className="text-muted-foreground text-xs">
          {field.description ?? t("startRunFileUpload")}
        </p>
        {problem !== undefined && (
          <p className="text-destructive text-xs">{t(`startRunFieldProblem.${problem}`)}</p>
        )}
      </div>
    );
  }

  if (isFileField(field)) {
    // Without uploads, a file comes from an App task, which stages it for the run.
    return (
      <div className="space-y-1.5">
        <p className="text-sm font-medium">{caption}</p>
        <p className="text-muted-foreground text-xs">{t("startRunFileField")}</p>
        {problem !== undefined && (
          <p className="text-destructive text-xs">{t(`startRunFieldProblem.${problem}`)}</p>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline gap-1.5">
        <Label htmlFor={id} className="flex items-baseline gap-1.5">
          {caption}
          {!field.required && (
            <span className="text-muted-foreground text-xs font-normal">
              {t("startRunOptional")}
            </span>
          )}
        </Label>
        {showType && (
          <span className="text-muted-foreground text-xs">
            {tw(`inputFields.types.${field.type}`)}
          </span>
        )}
      </div>
      {field.type === "choice" ? (
        <Select value={text} onValueChange={onChange}>
          <SelectTrigger id={id} aria-invalid={problem !== undefined}>
            <SelectValue placeholder={t("startRunChoose")} />
          </SelectTrigger>
          <SelectContent>
            {field.options.map((option) => (
              <SelectItem key={option} value={option}>
                {option}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ) : field.type === "string_list" ? (
        <>
          <Textarea
            id={id}
            aria-invalid={problem !== undefined}
            aria-describedby={`${id}-hint`}
            value={text}
            rows={3}
            onChange={(event) => onChange(event.target.value)}
          />
          <p id={`${id}-hint`} className="text-muted-foreground text-xs">
            {t("startRunListHint")}
          </p>
        </>
      ) : (
        <Input
          id={id}
          type={field.type === "date" ? "date" : field.type === "text" ? "text" : "number"}
          inputMode={
            field.type === "integer" ? "numeric" : field.type === "number" ? "decimal" : undefined
          }
          step={field.type === "number" ? "any" : undefined}
          aria-invalid={problem !== undefined}
          value={text}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
      {field.description !== null && (
        <p className="text-muted-foreground text-xs">{field.description}</p>
      )}
      {problem !== undefined && (
        <p className="text-destructive text-xs">{t(`startRunFieldProblem.${problem}`)}</p>
      )}
    </div>
  );
}
