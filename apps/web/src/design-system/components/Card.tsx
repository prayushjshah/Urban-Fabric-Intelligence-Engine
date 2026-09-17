import type { HTMLAttributes, ReactNode } from 'react';

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
  tone?: 'default' | 'sunken';
}

export function Card({ children, tone = 'default', className, ...rest }: CardProps) {
  return (
    <div className={['ds-card', `ds-card--${tone}`, className].filter(Boolean).join(' ')} {...rest}>
      {children}
    </div>
  );
}
