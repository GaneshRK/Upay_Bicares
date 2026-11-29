from pathlib import Path
from django.conf import settings
from django.core.files.storage import FileSystemStorage


class PrivateDocumentStorage(FileSystemStorage):
    """Local storage for KYC/application documents; deliberately has no public URL."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('location', Path(settings.BASE_DIR) / 'private_uploads')
        kwargs['base_url'] = '/_private_documents_not_public/'
        super().__init__(*args, **kwargs)

    def url(self, name):
        raise ValueError('Private documents cannot be accessed through a public URL.')
