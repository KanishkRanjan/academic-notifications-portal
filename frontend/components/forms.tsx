"use client";
import {
  useId,
  useState,
  type ComponentProps,
  type CSSProperties,
} from "react";
import { z } from "zod";
import { type Field } from "../lib/api";
import { ResponseUpload } from "./uploads";

/** The most choices of a dropdown that are shown as buttons instead. */
const FEW = 6;
const chosenOf = (value: unknown) => z.array(z.string()).catch([]).parse(value);
/** A whole number of columns that fits these words, so that the choices have the same width. */
const columns = (options: string[]) =>
  options.some((option) => option.length > 20)
    ? 1
    : options.length % 3 === 1 || options.length === 2
      ? 2
      : 3;

/** Whether a question has an answer, the way Django sees it. */
export const answered = (value: unknown) =>
  !(
    value === undefined ||
    value === null ||
    (typeof value === "string" && !value.trim()) ||
    value === false ||
    (Array.isArray(value) && !value.length)
  );

/**
 * One line that is typed. What stands in it stays as it was typed: a number that is written back
 * while somebody types turns "9.0" into "9", and 9.05 into 95.
 */
function TypedAnswer({
  value,
  onChange,
  ...input
}: Omit<ComponentProps<"input">, "value" | "onChange"> & {
  value: unknown;
  onChange: (value: string | number) => void;
}) {
  // The text and the answer it stands for. Another answer from outside takes its place.
  const [typed, setTyped] = useState({ text: String(value ?? ""), value });
  return (
    <input
      {...input}
      value={typed.value === value ? typed.text : String(value ?? "")}
      onChange={(e) => {
        const text = e.target.value;
        const next = input.type === "number" && text ? Number(text) : text;
        setTyped({ text, value: next });
        onChange(next);
      }}
    />
  );
}

/** The questions whose number or date the browser cannot read. It gives those as empty. */
export const unreadable = (fields: Field[]) =>
  fields
    .filter(
      ({ id }) =>
        document.getElementById(`question-${id}`)?.querySelector("input")
          ?.validity.badInput,
    )
    .map(({ id }) => id);

export function FormFields({
  fields,
  values,
  onChange,
  versionId,
  disabled = false,
  onUploadBusy,
  missing = [],
  unclear = [],
}: {
  fields: Field[];
  values: Record<string, unknown>;
  onChange: (key: string, value: unknown) => void;
  versionId?: number;
  disabled?: boolean;
  onUploadBusy?: (key: string, busy: boolean) => void;
  /** Required questions that were still empty when the form was sent. */
  missing?: string[];
  /** Questions whose answer could not be read when the form was sent. */
  unclear?: string[];
}) {
  const instance = useId();
  return (
    <div className="questions">
      {fields.map((field) => {
        const label = `${instance}-${field.id}`;
        const problem = unclear.includes(field.id)
          ? field.type === "date"
            ? "Enter the whole date."
            : "Enter one number, such as 12 or 7.5."
          : missing.includes(field.id)
            ? "Answer this question to send the form."
            : "";
        const about = {
          "aria-labelledby": label,
          "aria-required": field.required || undefined,
          "aria-invalid": !!problem || undefined,
          "aria-describedby": problem ? `${label}-missing` : undefined,
        };
        const options = field.options ?? [];
        const one =
          field.type === "radio" ||
          (field.type === "select" && options.length <= FEW);
        return (
          <div className="question" key={field.id} id={`question-${field.id}`}>
            <p id={label} className="question-label">
              {field.label}
              {!field.required && <span> Optional</span>}
            </p>
            {one || field.type === "multi" ? (
              <div
                className="question-choices"
                role={one ? "radiogroup" : "group"}
                style={{ "--columns": columns(options) } as CSSProperties}
                {...about}
              >
                {options.map((option) => (
                  <label key={option}>
                    <input
                      disabled={disabled}
                      type={one ? "radio" : "checkbox"}
                      name={label}
                      checked={
                        one
                          ? values[field.id] === option
                          : chosenOf(values[field.id]).includes(option)
                      }
                      onChange={(e) => {
                        const before = chosenOf(values[field.id]);
                        onChange(
                          field.id,
                          one
                            ? option
                            : e.target.checked
                              ? [...before, option]
                              : before.filter((x) => x !== option),
                        );
                      }}
                    />
                    <span>{option}</span>
                  </label>
                ))}
              </div>
            ) : field.type === "select" ? (
              <select
                {...about}
                disabled={disabled}
                value={String(values[field.id] ?? "")}
                onChange={(e) => onChange(field.id, e.target.value)}
              >
                <option value="">Choose an option</option>
                {options.map((option) => (
                  <option key={option} value={option}>
                    {option}
                  </option>
                ))}
              </select>
            ) : field.type === "textarea" ? (
              <textarea
                {...about}
                disabled={disabled}
                value={String(values[field.id] ?? "")}
                onChange={(e) => onChange(field.id, e.target.value)}
              />
            ) : field.type === "checkbox" ? (
              <div className="question-choices">
                <label>
                  <input
                    {...about}
                    disabled={disabled}
                    type="checkbox"
                    checked={values[field.id] === true}
                    onChange={(e) => onChange(field.id, e.target.checked)}
                  />
                  <span>I confirm</span>
                </label>
              </div>
            ) : field.type === "upload" ? (
              <ResponseUpload
                labelId={label}
                versionId={versionId}
                value={values[field.id]}
                disabled={disabled}
                optional={!field.required}
                onChange={(value) => onChange(field.id, value)}
                onBusyChange={(busy) => onUploadBusy?.(field.id, busy)}
              />
            ) : (
              <TypedAnswer
                {...about}
                disabled={disabled}
                type={field.type}
                step={field.type === "number" ? "any" : undefined}
                value={values[field.id]}
                onChange={(value) => onChange(field.id, value)}
              />
            )}
            {one && !field.required && !disabled && !!values[field.id] && (
              <button
                type="button"
                className="text-button question-clear"
                aria-label={`Clear answer to ${field.label}`}
                onClick={(e) => {
                  // The button goes away, so the keyboard stays with the question.
                  e.currentTarget.parentElement
                    ?.querySelector("input")
                    ?.focus();
                  onChange(field.id, "");
                }}
              >
                Clear answer
              </button>
            )}
            {problem && (
              <p id={`${label}-missing`} className="question-missing">
                {problem}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}
