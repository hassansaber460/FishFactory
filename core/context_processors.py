from core.models import FactoryDisplayConfig, InvoiceDesignTemplate


def invoice_design_context(request):
    req_tpl = (request.GET.get("template") or "").strip().upper()
    if req_tpl in InvoiceDesignTemplate.values:
        tpl = req_tpl
    else:
        tpl = FactoryDisplayConfig.get_active_invoice_template()
    return {"active_invoice_template": tpl}
