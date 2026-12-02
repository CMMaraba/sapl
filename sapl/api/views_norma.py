import re
from collections.abc import Mapping
from urllib.parse import urlsplit

from django.apps.registry import apps
from django.db import transaction
from django.utils import timezone
from rest_framework.decorators import action
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from drfautoapi.drfautoapi import ApiViewSetConstrutor, customize
from sapl.norma.models import NormaJuridica, PublicacaoOficialAnexada
from sapl.utils import get_client_ip


_FAMEP_CODE = re.compile(r'[0-9A-Fa-f]{8}', re.ASCII)
_URL_TOKEN = re.compile(r'https?://[^\s<>"\']+', re.IGNORECASE)
_FAMEP_PATH = re.compile(r'/famep/(?:download/)?materia/([0-9a-f]{8})(?:/[0-9a-f]{64})?/?', re.IGNORECASE)


def _publication_codes(observacao):
    for token in _URL_TOKEN.findall(observacao):
        try:
            url = urlsplit(token.rstrip('.,;:)]}'))
            if url.username or url.password or url.port not in (None, 443 if url.scheme == 'https' else 80):
                continue
        except ValueError:
            continue
        if url.hostname not in {'www.diariomunicipal.com.br', 'diariomunicipal.com.br'}:
            continue
        if match := _FAMEP_PATH.fullmatch(url.path):
            yield match[1].upper()


ApiViewSetConstrutor.build_class([
    model for model in apps.get_app_config('norma').get_models()
    if model is not PublicacaoOficialAnexada
])


@customize(NormaJuridica)
class _NormaJuridicaViewSet:

    @action(detail=True, methods=['patch'], url_path='anexar-publicacao-oficial')
    def anexar_publicacao_oficial(self, request, pk=None, **kwargs):
        """Acrescenta uma referência FAMEP à observação corrente da norma."""
        if not isinstance(request.data, Mapping):
            return Response({'detail': 'Informe o provedor e o código da publicação.'}, status=400)
        provider = request.data.get('provider')
        codigo = request.data.get('codigo')
        if provider != 'famep' or not isinstance(codigo, str) or not _FAMEP_CODE.fullmatch(codigo):
            return Response({'detail': 'Provedor ou código de publicação inválido.'}, status=400)

        codigo = codigo.upper()
        url = f'https://www.diariomunicipal.com.br/famep/materia/{codigo}'
        with transaction.atomic():
            norma = get_object_or_404(self.get_queryset().select_for_update(), pk=pk)
            self.check_object_permissions(request, norma)
            observacao = norma.observacao or ''
            _, first_confirmation = PublicacaoOficialAnexada.objects.get_or_create(
                norma=norma, provedor=provider, codigo=codigo,
            )
            if codigo in _publication_codes(observacao):
                return Response({'status': 'already_present', 'canonical_url': url})
            if not first_confirmation:
                return Response({'status': 'removed', 'canonical_url': url})

            separator = '\n' if observacao and not observacao.endswith('\n') else ''
            norma.observacao = f'{observacao}{separator}Publicação oficial: {url}'
            norma.user = request.user
            norma.ip = get_client_ip(request)
            norma.ultima_edicao = timezone.now()
            norma.save(update_fields=['observacao', 'data_ultima_atualizacao', 'user', 'ip', 'ultima_edicao'])

        return Response({'status': 'appended', 'canonical_url': url})
