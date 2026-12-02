from datetime import date

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from rest_framework.test import APIClient

from sapl.base.models import AuditLog
from sapl.norma.models import NormaJuridica, TipoNormaJuridica


@pytest.mark.django_db
def test_append_publication_preserves_observation_and_needs_change_permission():
    model = get_user_model()
    editor = model.objects.create_user(username='publication-editor')
    creator = model.objects.create_user(username='publication-creator')
    for user, codename in ((editor, 'change_normajuridica'), (creator, 'add_normajuridica')):
        user.user_permissions.add(Permission.objects.get(content_type__app_label='norma', codename=codename))
    kind = TipoNormaJuridica.objects.create(sigla='TFP', descricao='Norma de teste de publicação')
    prefix = 'Diário Oficial - Edição 4097\nAnotação do operador.'
    norma = NormaJuridica.objects.create(tipo=kind, numero='29', ano=2026, esfera_federacao='M',
                                         data=date(2026, 1, 1), ementa='Caso de teste', observacao=prefix)
    url = f'/api/norma/normajuridica/{norma.pk}/anexar-publicacao-oficial/'
    client = APIClient()
    body = {'provider': 'famep', 'codigo': 'aabbccdd'}
    assert client.patch(url, body, format='json').status_code == 401
    client.force_authenticate(user=creator)
    assert client.patch(url, body, format='json').status_code == 403
    client.force_authenticate(user=editor)
    assert client.patch(url, {'provider': 'famep', 'codigo': 'https://external.invalid/'}, format='json').status_code == 400
    response = client.patch(url, body, format='json')
    assert response.status_code == 200, response.content
    canonical = 'https://www.diariomunicipal.com.br/famep/materia/AABBCCDD'
    assert response.json() == {'status': 'appended', 'canonical_url': canonical}
    norma.refresh_from_db()
    assert norma.observacao == f'{prefix}\nPublicação oficial: {canonical}'
    assert norma.user_id == editor.pk
    updated = norma.data_ultima_atualizacao
    assert AuditLog.objects.filter(object_id=norma.pk, model_name='NormaJuridica',
                                   operation='U', username=editor.username).exists()
    assert client.patch(url, body, format='json').json()['status'] == 'already_present'
    norma.refresh_from_db()
    assert norma.data_ultima_atualizacao == updated

    # A primeira resposta pode se perder. Uma retentativa nunca desfaz remoção humana.
    NormaJuridica.objects.filter(pk=norma.pk).update(observacao=prefix)
    assert client.patch(url, body, format='json').json()['status'] == 'removed'
    norma.refresh_from_db()
    assert norma.observacao == prefix
    assert client.get('/api/norma/publicacaooficialanexada/').status_code == 404


@pytest.mark.django_db
def test_append_recognizes_authenticated_readable_link_equivalents():
    from sapl.api.views_norma import _publication_codes

    digest = '0' * 64
    assert list(_publication_codes(f'(http://diariomunicipal.com.br/famep/materia/aabbccdd/{digest}/)')) == ['AABBCCDD']
    assert list(_publication_codes('https://elsewhere.invalid/?x=https://www.diariomunicipal.com.br/famep/materia/AABBCCDD')) == []
    assert list(_publication_codes('https://www.diariomunicipal.com.br/famep/materia/AABBCCDD.pdf')) == []


@pytest.mark.django_db
def test_old_norma_form_preserves_link_and_offers_reconciliation(monkeypatch, client):
    from django.test import RequestFactory

    from sapl.norma.forms import NormaJuridicaForm
    from sapl.norma.views import NormaCrud

    editor = get_user_model().objects.create_user(username='stale-form-editor')
    editor.user_permissions.add(Permission.objects.get(content_type__app_label='norma', codename='change_normajuridica'))
    kind = TipoNormaJuridica.objects.create(sigla='POP', descricao='Publicação de teste')
    norma = NormaJuridica.objects.create(tipo=kind, numero='12', ano=2026, esfera_federacao='M',
                                        data=date(2026, 1, 1), ementa='Ementa', observacao='Anotação')
    view = NormaCrud.UpdateView()
    view.kwargs = {'pk': norma.pk}
    token = view._observation_token(norma)
    current = 'Anotação\nPublicação oficial: https://www.diariomunicipal.com.br/famep/materia/1122AADD'
    patch = APIClient()
    patch.force_authenticate(user=editor)
    result = patch.patch(f'/api/norma/normajuridica/{norma.pk}/anexar-publicacao-oficial/',
                         {'provider': 'famep', 'codigo': '1122AADD'}, format='json')
    assert result.status_code == 200, result.content

    form = NormaJuridicaForm({
        'tipo': kind.pk, 'numero': '12', 'ano': '2026', 'data': '2026-01-01',
        'esfera_federacao': 'M', 'ementa': 'Ementa', 'observacao': 'Minha edição ainda não salva',
        'observacao_base': token,
    }, instance=norma)
    assert form.is_valid(), form.errors
    request = RequestFactory().post(f'/norma/{norma.pk}/edit')
    request.user = editor
    view.request = request
    monkeypatch.setattr(view, 'form_invalid', lambda invalid_form: invalid_form)
    stale = view.form_valid(form)
    assert current in stale.errors['observacao'][0]
    norma.refresh_from_db()
    assert norma.observacao == current

    refreshed_token = stale['observacao_base'].value()
    assert refreshed_token != token
    assert refreshed_token == view._observation_token(norma)
    reconciled = f'{current}\nMinha edição ainda não salva'
    client.force_login(editor)
    outcome = client.post(f'/norma/{norma.pk}/edit', {
        **stale.data, 'observacao_base': refreshed_token, 'observacao': reconciled,
    })
    assert outcome.status_code == 302, outcome.content[:300]
    norma.refresh_from_db()
    assert norma.observacao == reconciled
