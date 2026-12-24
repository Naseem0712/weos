-- Add to existing ENQUIRIES D1. No row references an enquiry or visitor.
CREATE TABLE IF NOT EXISTS marketing_daily (
 day TEXT NOT NULL CHECK(length(day)=10),
 kind TEXT NOT NULL CHECK(kind IN ('html_view','enquiry')),
 page TEXT NOT NULL CHECK(page IN ('/software','/software/window-quotation','/software/fabrication-costing','/software/cutting-list','/software/stock-offcuts','/software/pdf-qr-quotes','/software/project-accounts','/software/glass-metal-fabrication','/software/company-setup','/software/shower-partition','/software/telescopic-sliding','/software/window-design','/software/sliding-window','/software/casement-window','/software/domal-window','/software/folding-door','/software/glass-partition','/software/glass-railing','/software/staircase-railing','/software/aluminium-louvers','/software/pergola-skylight','/software/iron-gate','/software/iron-grill','/software/iron-fabrication','/software/fabrication-estimator','/software/quote-markup-revision','/software/quote-sharing','/software/customer-management','/software/approved-orders','/software/glass-cut-sizes','/software/profile-cutting','/software/supplier-order','/software/factory-production','/software/advance-receipts','/software/customer-ledger','/software/project-expenses','/software/labour-vendor-accounts','/software/outside-quote-import','/software/materials-hardware-library','/software/currency-settings','/software/install-weos','/software/cladding-design','/software/ventilator-design','/software/enquiry')),
 channel TEXT NOT NULL CHECK(channel IN ('weos_mcp','other')),
 intent TEXT NOT NULL CHECK(intent IN ('none','quote','measurement','other')),
 request_count INTEGER NOT NULL DEFAULT 0 CHECK(request_count>=0),
 CHECK((kind='html_view' AND intent='none') OR (kind='enquiry' AND intent<>'none')),
 PRIMARY KEY(day,kind,page,channel,intent)
);
