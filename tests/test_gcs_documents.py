"""Documents: GCS PDF loading for the policy and customer profile (offline)."""

from __future__ import annotations

import pytest

from loan import loan
from pdf_helpers import make_minimal_pdf

from conftest import PROJECT_ROOT


def test_extract_text_from_pdf_reads_a_generated_document():
  text = loan.extract_text_from_pdf(make_minimal_pdf("Example National Bank Loan Policy"))
  assert "Example National Bank Loan Policy" in text


def test_load_pdf_text_from_gcs_uses_the_injected_downloader():
  buckets_and_blobs = []

  def fake_downloader(bucket, blob_name):
    buckets_and_blobs.append((bucket, blob_name))
    return make_minimal_pdf(f"Contents of {blob_name}")

  text = loan.load_pdf_text_from_gcs("bank-docs", "loan-policy.pdf", downloader=fake_downloader)
  assert buckets_and_blobs == [("bank-docs", "loan-policy.pdf")]
  assert "Contents of loan-policy.pdf" in text


def test_load_loan_policy_downloads_from_the_bucket_in_the_environment(monkeypatch):
  downloads = []

  def fake_download(bucket, blob_name):
    downloads.append((bucket, blob_name))
    return make_minimal_pdf("Debt to Equity Ratio: 7")

  monkeypatch.setattr(loan, "LOAN_DOCUMENTS_BUCKET", "bank-documents")
  monkeypatch.setattr(loan, "LOAN_POLICY_BLOB_NAME", "loan-policy.pdf")
  monkeypatch.setattr(loan, "_download_blob_as_bytes", fake_download)

  text = loan.load_loan_policy()
  assert downloads == [("bank-documents", "loan-policy.pdf")]
  assert "Debt to Equity Ratio: 7" in text


def test_load_customer_profile_downloads_from_the_bucket_in_the_environment(monkeypatch):
  downloads = []

  def fake_download(bucket, blob_name):
    downloads.append((bucket, blob_name))
    return make_minimal_pdf("Customer Profile of Chris Scott")

  monkeypatch.setattr(loan, "LOAN_DOCUMENTS_BUCKET", "bank-documents")
  monkeypatch.setattr(loan, "LOAN_CUSTOMER_INFO_BLOB_NAME", "loan-customer-info.pdf")
  monkeypatch.setattr(loan, "_download_blob_as_bytes", fake_download)

  assert "Chris Scott" in loan.load_customer_profile()
  assert downloads == [("bank-documents", "loan-customer-info.pdf")]


def test_document_tools_fail_clearly_when_the_bucket_is_not_configured(monkeypatch):
  monkeypatch.setattr(loan, "LOAN_DOCUMENTS_BUCKET", "")
  with pytest.raises(ValueError, match="LOAN_DOCUMENTS_BUCKET"):
    loan.load_loan_policy()
  with pytest.raises(ValueError, match="LOAN_DOCUMENTS_BUCKET"):
    loan.load_customer_profile()


def test_official_policy_pdf_in_docs_parses_and_contains_the_criteria():
  """The real docs/loan-policy.pdf that will be uploaded to GCS must be readable."""
  pdf_bytes = (PROJECT_ROOT / "docs" / "loan-policy.pdf").read_bytes()
  text = loan.extract_text_from_pdf(pdf_bytes)
  assert "Debt to Equity Ratio" in text
  assert "Customer Rating" in text
  assert "Auto Loans $10,000 and up" in text
  assert "Personal Loans $5000 and up" in text
  # The numbers the unit tests rely on.
  assert "Excellent" in text and "Poor" in text


def test_official_customer_profile_pdf_in_docs_parses():
  pdf_bytes = (PROJECT_ROOT / "docs" / "loan-customer-info.pdf").read_bytes()
  text = loan.extract_text_from_pdf(pdf_bytes)
  assert "Customer Profile of Chris Scott" in text
