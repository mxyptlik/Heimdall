export interface StatementData {
  demoBalanceMinor: string;
  currency: string;
  payments: readonly {
    paymentId: string;
    kind: string;
    amountMinor: string;
    currency: string;
    status: string;
    createdAt: string;
  }[];
}
function escapeHtml(value: string) {
  return value.replace(
    /[&<>"']/g,
    (character) =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[character]!,
  );
}
/** Download-only passive document. Every value is escaped; it is never mounted as HTML in the app. */
export function demoStatement(workspaceId: string, data: StatementData): string {
  const rows = data.payments
    .map(
      (payment) =>
        `<tr>${[payment.paymentId, payment.kind, payment.amountMinor + ' ' + payment.currency, payment.status, payment.createdAt].map((value) => `<td>${escapeHtml(value)}</td>`).join('')}</tr>`,
    )
    .join('');
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>Heimdall demo statement</title><style>body{font:16px/1.7 system-ui,sans-serif;margin:48px;color:#292724}h1{font-size:36px}table{border-collapse:collapse;width:100%}td,th{padding:12px;border-bottom:1px solid #d6cfc5;text-align:left;overflow-wrap:anywhere}.notice{border:2px solid #ad3d18;padding:16px;color:#ad3d18}.watermark{position:fixed;bottom:10%;left:10%;font-size:8vw;opacity:.12;transform:rotate(-20deg);pointer-events:none}@media print{body{margin:16mm}.notice{color:#000}}@page{margin:15mm}</style></head><body><div class="watermark" aria-hidden="true">DEMO ONLY</div><h1>Heimdall demo statement</h1><p class="notice"><strong>DEMO ONLY — NO MONEY MOVED.</strong> This is a simulation record, not a tax invoice, receipt, commercial offer or proof of inference funding.</p><p>Workspace: ${escapeHtml(workspaceId)}</p><p>Demo balance: ${escapeHtml(data.demoBalanceMinor)} ${escapeHtml(data.currency)} (sandbox units)</p><table><caption>Simulated payment history</caption><thead><tr><th>Payment</th><th>Kind</th><th>Amount</th><th>Status</th><th>Recorded at</th></tr></thead><tbody>${rows || '<tr><td colspan="5">No simulated payments recorded.</td></tr>'}</tbody></table><p>Demo funds cannot change real usage limits or grant inference entitlement. Open this file in a browser to print or save it as a PDF.</p></body></html>`;
}
