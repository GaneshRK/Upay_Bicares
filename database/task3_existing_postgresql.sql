-- Run ONLY against an existing UPAY PostgreSQL database before `migrate --fake-initial`.
-- Back up the database first. Do not run this on a fresh database.
ALTER TABLE core_loanapplication ADD COLUMN applicant_name varchar(160) NOT NULL DEFAULT '';
ALTER TABLE core_loanapplication ADD COLUMN applicant_email varchar(254) NOT NULL DEFAULT '';
ALTER TABLE core_loanapplication ADD COLUMN applicant_phone varchar(20) NOT NULL DEFAULT '';
ALTER TABLE core_loanapplication ADD COLUMN address text NOT NULL DEFAULT '';
ALTER TABLE core_loanapplication ADD COLUMN date_of_birth date NULL;
ALTER TABLE core_loanapplication ADD COLUMN employment_type varchar(20) NOT NULL DEFAULT '';
ALTER TABLE core_loanapplication ADD COLUMN existing_loans varchar(3) NOT NULL DEFAULT 'NO';
ALTER TABLE core_loanapplication ADD COLUMN existing_loan_details text NOT NULL DEFAULT '';
ALTER TABLE core_loanapplication ADD COLUMN aadhaar_number varchar(12) NOT NULL DEFAULT '';
ALTER TABLE core_loanapplication ADD COLUMN pan_number varchar(10) NOT NULL DEFAULT '';
ALTER TABLE core_loanapplication ADD COLUMN identity_document varchar(100) NULL;
ALTER TABLE core_loanapplication ADD COLUMN address_document varchar(100) NULL;
ALTER TABLE core_loanapplication ADD COLUMN income_document varchar(100) NULL;
