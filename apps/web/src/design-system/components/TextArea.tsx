import { useId, type Ref, type TextareaHTMLAttributes } from 'react';

export interface TextAreaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  label: string;
  hideLabel?: boolean;
  hint?: string;
  size?: 'md' | 'lg';
  ref?: Ref<HTMLTextAreaElement>;
}

export function TextArea({
  label,
  hideLabel,
  hint,
  size = 'md',
  className,
  id,
  ref,
  ...rest
}: TextAreaProps) {
  const autoId = useId();
  const fieldId = id ?? autoId;
  const hintId = hint ? `${fieldId}-hint` : undefined;
  return (
    <div className={['ds-field', className].filter(Boolean).join(' ')}>
      <label htmlFor={fieldId} className={hideLabel ? 'visually-hidden' : 'ds-field__label'}>
        {label}
      </label>
      <textarea
        ref={ref}
        id={fieldId}
        aria-describedby={hintId}
        className={`ds-textarea ds-textarea--${size}`}
        {...rest}
      />
      {hint ? (
        <p id={hintId} className="ds-field__hint">
          {hint}
        </p>
      ) : null}
    </div>
  );
}
