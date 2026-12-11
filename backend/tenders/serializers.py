from rest_framework import serializers
from .models import Tender,TenderIntelligence,BidReadinessAnalysis,BidAnalysis
import fitz
from pathlib import Path

class TenderSerializer(serializers.ModelSerializer):

    MAX_FILE_SIZE = 20 * 1024 * 1024
    MAX_PAGES = 30

    class Meta:
        model = Tender
        fields = [
            "id",
            "title",
            "description",
            "deadline",
            "document",
            "created_at",
        ]

    def validate_document(self, document):

        if document is None:
            return document

        if document.size == 0:
            raise serializers.ValidationError(
                "The uploaded file is empty."
            )

        if document.size > self.MAX_FILE_SIZE:
            raise serializers.ValidationError(
                "PDF file size must not exceed 20 MB."
            )

        extension = Path(document.name).suffix.lower()

        if extension != ".pdf":
            raise serializers.ValidationError(
                "Only PDF documents are supported."
            )

        try:
            document.seek(0)

            header = document.read(5)

            if header != b"%PDF-":
                raise serializers.ValidationError(
                    "The uploaded file is not a valid PDF."
                )

            document.seek(0)

            pdf_bytes = document.read()

            with fitz.open(
                stream=pdf_bytes,
                filetype="pdf"
            ) as pdf:

                if pdf.needs_pass:
                    raise serializers.ValidationError(
                        "Password-protected PDFs are not supported."
                    )

                if pdf.page_count == 0:
                    raise serializers.ValidationError(
                        "The PDF contains no pages."
                    )

                if pdf.page_count > self.MAX_PAGES:
                    raise serializers.ValidationError(
                        "PDFs must not exceed 30 pages."
                    )

        except serializers.ValidationError:
            raise

        except Exception:
            raise serializers.ValidationError(
                "The PDF could not be opened or is corrupted."
            )

        finally:
            document.seek(0)

        return document

class TenderQuestionSerializer(serializers.Serializer):

    question = serializers.CharField(
        required=True,
        allow_blank=False,
        max_length=2000
    )

    history = serializers.ListField(
        child=serializers.DictField(),
        required=False,
        default=list,
        max_length=20
    )

class TenderIntelligenceSerializer(serializers.ModelSerializer):
    class Meta:
        model=TenderIntelligence
        fields=[
             "eligibility_requirements",
            "financial_requirements",
            "technical_requirements",
            "experience_requirements",
            "required_documents",
            "deadlines",
            "project_duration",
            "penalties",
            "created_at",
            "updated_at",
        ]

class BidReadinessAnalysisSerializer(serializers.ModelSerializer):

    class Meta:
        model = BidReadinessAnalysis
        fields = [
            "tender",
            "company",
            "matched_requirements",
            "missing_requirements",
            "critical_missing_requirements",
            "score",
            "readiness",
            "bid_ready",
            "created_at",
            "updated_at",
        ]   

class BidAnalysisSerializer(serializers.ModelSerializer):

    class Meta:
        model = BidAnalysis
        fields = [
            "tender",
            "company",
            "recommendation",
            "summary",
            "critical_blockers",
            "priority_actions",
            "strengths",
            "created_at",
            "updated_at",
        ]