import React from "react";

export function CompanyPriorityBadge({ companies }) {
  const model = window.tenantCompanyPriorityModel?.(companies);
  if (!model?.current.length) return null;

  return (
    <span className="badge new-company-badge" data-new-company-badge="">
      {model.label} ·{" "}
      {model.current.map((company, index) => (
        <span key={company.id} data-company-priority-expires={company.expires_on}
          className={index === 0 ? "new-company-first" : undefined}>
          {company.name}
        </span>
      ))}
    </span>
  );
}
