"""Verified historic acquisition cost report, not a refund calculator."""
from decimal import Decimal
from apps.campaigns.models import RemoteAdOperation
from apps.finance.models import AdvertisingOrder, WalletLedgerEntry, AccountFundingTransfer
from apps.finance.financial_recovery import assert_order_funding
from apps.finance.automatic_budget import binding, _transfer_valid
from apps.finance.managed_budget_increase import parse_managed_increase_quote

K=WalletLedgerEntry.EntryType


def _ledger(customer,key,kind,value,order_id=None):
    row=WalletLedgerEntry.objects.filter(idempotency_key=key).first()
    if value==0:
        return row is None
    return bool(row and row.wallet.customer_id==customer.pk and row.entry_type==kind
        and row.amount_irr==value and row.related_order_id==order_id)


def historical_cost(campaign):
    """No current-rate conversion, no assumption about unspent or returned TON."""
    lots=[]
    unresolved=0
    orders=AdvertisingOrder.objects.filter(campaign_id=campaign.pk)
    for order in orders.filter(status=AdvertisingOrder.Status.COMPLETED):
        try:
            if order.customer_id!=campaign.customer_id or orders.count()!=1:
                raise ValueError
            assert_order_funding(campaign,order)
            cost,fee=order.advertising_budget_irr,order.service_fee_irr
            buffer=order.total_irr-cost-fee
            if (cost<=0 or fee<0 or buffer<0 or not _ledger(campaign.customer,f"settle-{order.pk}-allocation",K.CREDIT_ALLOCATION,cost,order.pk)
                    or not _ledger(campaign.customer,f"settle-{order.pk}-fee",K.SERVICE_FEE,fee,order.pk)
                    or not _ledger(campaign.customer,f"settle-{order.pk}-buffer",K.RESERVATION_RELEASE,buffer,order.pk)):
                raise ValueError
            lots.append({"source":"order","id":str(order.pk),"ton":str(order.ton_allocation),
                         "principal_irr":cost,"fee_irr":fee,"released_buffer_irr":buffer})
        except (ValueError,AttributeError):
            unresolved+=1
    for op in RemoteAdOperation.objects.filter(advertisement__campaign=campaign,
            action="increase_budget",status="completed").select_related("advertisement"):
        # Direct-account increases have no IRR acquisition cost.
        if op.request_payload.get("native"):
            continue
        try:
            q=parse_managed_increase_quote(op.request_payload,allow_expired=True)
            transfer=AccountFundingTransfer.objects.filter(operation=op).first()
            if (not _transfer_valid(op,binding(campaign,op.advertisement),transfer)
                    or not _ledger(campaign.customer,f"budget-{op.pk}-allocation",K.CREDIT_ALLOCATION,q.cost)
                    or not _ledger(campaign.customer,f"budget-{op.pk}-fee",K.SERVICE_FEE,q.fee)
                    or not _ledger(campaign.customer,f"budget-{op.pk}-buffer",K.RESERVATION_RELEASE,q.buffer)):
                raise ValueError
            lots.append({"source":"increase","id":str(op.pk),"ton":str(q.ton),
                         "principal_irr":q.cost,"fee_irr":q.fee,"released_buffer_irr":q.buffer})
        except (ValueError,AttributeError):
            unresolved+=1
    return {"campaign_id":str(campaign.pk),"verified_lots":lots,"unresolved_completed_sources":unresolved,
        "historical_ton":str(sum((Decimal(l["ton"]) for l in lots),Decimal(0))),
        "historical_principal_irr":sum(l["principal_irr"] for l in lots),
        "historical_fee_irr":sum(l["fee_irr"] for l in lots),
        "refundable_irr":None,"refund_eligible":False,
        "note":"Historical purchases only; consumption, returned credit and refundable cost basis are not established."}
