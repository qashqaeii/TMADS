import uuid
from unittest.mock import patch

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.campaigns.models import Campaign
from apps.finance.models import Payment, Wallet, WalletLedgerEntry
from apps.support.models import SupportTicket, SupportMessage
from apps.support import intelligent

pytestmark=pytest.mark.django_db


def payment_for(user,**overrides):
    data=dict(customer=user.customer_profile,gateway="zibal",amount_irr=100000,
        status=Payment.Status.VERIFIED,idempotency_key=str(uuid.uuid4()))
    return Payment.objects.create(**{**data,**overrides})


def test_classifier_conservative():
    assert intelligent.classify(subject="کیف پول من")=="wallet"
    assert intelligent.classify(subject="رد شدن تبلیغ")=="rejection"
    assert intelligent.classify(subject="بازپرداخت")=="refund"
    assert intelligent.classify(subject="پرداخت و بازپرداخت")=="general"
    assert intelligent.classify(topic="account",subject="پرداخت")=="account"


def test_guide_no_ticket_or_financial_write(client,customer_user):
    p=payment_for(customer_user)
    client.force_login(customer_user)
    url=reverse("support:create")
    response=client.post(url,{"action":"guide","topic":"payment","payment_id":p.pk,
        "subject":"پرداخت","body":"مشکل"})
    assert response.status_code==200
    assert response.context["guide"]["code"]=="payment_mismatch"
    assert not SupportTicket.objects.exists()
    assert not WalletLedgerEntry.objects.exists()


def test_matched_payment_receipt_is_not_current_balance(customer_user):
    p=payment_for(customer_user)
    wallet,_=Wallet.objects.get_or_create(customer=p.customer)
    wallet.available_irr=100000
    wallet.save(update_fields=["available_irr"])
    WalletLedgerEntry.objects.create(wallet=wallet,entry_type="deposit",amount_irr=100000,
        idempotency_key="payment-"+p.idempotency_key,balance_after_available=100000,balance_after_reserved=0)
    assert intelligent.guide(p.customer,"payment",payment=p)["code"]=="payment_credited"
    wallet.available_irr=1
    wallet.save(update_fields=["available_irr"])
    assert intelligent.guide(p.customer,"payment",payment=p)["code"]=="payment_mismatch"


def test_foreign_payment_and_campaign_not_exposed(client,customer_user):
    other=User.objects.create_user(username="support-other",role=User.Role.CUSTOMER)
    p=payment_for(other)
    c=Campaign.objects.create(customer=other.customer_profile,name="private-campaign")
    client.force_login(customer_user)
    url=reverse("support:create")
    assert client.get(url,{"payment":p.pk}).status_code==404
    assert client.post(url,{"action":"guide","campaign_id":c.pk}).status_code==404
    assert not SupportTicket.objects.exists()


def test_duplicate_submit_and_evidence_priority(client,customer_user):
    p=payment_for(customer_user)
    client.force_login(customer_user)
    url=reverse("support:create")
    data={"action":"create","request_key":str(uuid.uuid4()),"topic":"payment","payment_id":str(p.pk),
        "subject":"پرداخت","body":"شارژ ثبت نشده","priority":"low"}
    first=client.post(url,data)
    second=client.post(url,data)
    assert first.status_code==second.status_code==302 and first.url==second.url
    ticket=SupportTicket.objects.get()
    assert ticket.priority=="high" and ticket.related_payment_id==p.pk
    assert ticket.messages.count()==1 and not ticket.messages.filter(is_staff=True).exists()
    assert intelligent.summary()["waiting"]==1
    assert client.post(url,{**data,"body":"متن متفاوت"}).status_code==200
    assert SupportTicket.objects.count()==1


def test_manager_suggestion_keeps_waiting_queue(client,customer_user):
    p=payment_for(customer_user)
    t=SupportTicket.objects.create(customer=p.customer,subject="پرداخت",category="payment",related_payment_id=p.pk)
    SupportMessage.objects.create(ticket=t,author=customer_user,body="پرداخت")
    manager=User.objects.create_user(username="support-manager-2",role=User.Role.ADMIN)
    client.force_login(manager)
    response=client.get(reverse("operations:support_detail",args=[t.pk]))
    assert response.status_code==200 and response.context["guide"]["code"]=="payment_mismatch"
    assert intelligent.summary()["waiting"]==1 and t.messages.count()==1
    assert client.get(reverse("operations:support_inbox"),{"category":"payment"}).context["page_obj"].paginator.count==1


def test_customer_can_resolve_and_reopen_with_message(client,customer_user):
    t=SupportTicket.objects.create(customer=customer_user.customer_profile,subject="question")
    SupportMessage.objects.create(ticket=t,author=customer_user,body="question")
    client.force_login(customer_user)
    url=reverse("support:detail",args=[t.pk])
    assert client.post(url,{"action":"resolve","version":t.updated_at.isoformat()}).status_code==302
    t.refresh_from_db()
    assert t.status=="resolved"
    data={"action":"reopen","version":t.updated_at.isoformat(),"body":"still unresolved"}
    assert client.post(url,data).status_code==302
    assert client.post(url,data).status_code==302
    t.refresh_from_db()
    assert t.status=="open" and t.messages.count()==2
    assert intelligent.summary()["waiting"]==1


def test_uncertain_campaign_never_recommends_new_order(customer_user):
    c=Campaign.objects.create(customer=customer_user.customer_profile,status="reconciliation")
    report=intelligent.guide(c.customer,"campaign",campaign=c)
    assert report["code"]=="campaign_reconciliation" and report["priority"]=="high"
