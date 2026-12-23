"""
Paddock Solutions — Permission codes and default matrix per role.

PERMISSION_CODES: canonical list of granular permission codes.
DEFAULT_PERMISSIONS: which permissions each role has by default.
Tenant admins can override these defaults via TenantPermissionOverride.
"""

PERMISSION_CODES: dict[str, str] = {
    # OS
    "os.view": "Ver lista e detalhe de OS",
    "os.create": "Criar nova OS",
    "os.edit": "Editar OS existente",
    "os.transition": "Avançar/retroceder status",
    "os.billing": "Faturar OS (emitir NF)",
    "os.delete": "Cancelar OS",
    # Cadastros
    "cadastros.view": "Ver pessoas, seguradoras, etc",
    "cadastros.edit": "Criar/editar cadastros",
    "cadastros.catalog": "Gerenciar catálogo (serviços, peças)",
    # Compras
    "compras.view": "Ver pedidos e cotações",
    "compras.create": "Criar pedidos de compra",
    "compras.approve": "Aprovar OC",
    # Estoque
    "estoque.view": "Ver estoque",
    "estoque.move": "Dar entrada/saída",
    # Financeiro
    "financeiro.view": "Ver contas a pagar/receber",
    "financeiro.edit": "Registrar pagamentos/recebimentos",
    # Fiscal
    "fiscal.view": "Ver notas fiscais",
    "fiscal.emit": "Emitir NF-e/NFS-e/NFC-e",
    # Admin
    "admin.users": "Gerenciar usuários",
    "admin.permissions": "Configurar matriz de permissões",
    "admin.settings": "Configurações do sistema",
}

DEFAULT_PERMISSIONS: dict[str, list[str]] = {
    "OWNER": list(PERMISSION_CODES.keys()),
    "ADMIN": list(PERMISSION_CODES.keys()),
    "MANAGER": [
        "os.view", "os.create", "os.edit", "os.transition", "os.billing",
        "cadastros.view", "cadastros.edit", "cadastros.catalog",
        "compras.view", "compras.create", "compras.approve",
        "estoque.view", "estoque.move",
        "financeiro.view", "fiscal.view", "fiscal.emit",
    ],
    "CONSULTANT": [
        "os.view", "os.create", "os.edit", "os.transition",
        "cadastros.view",
        "compras.view",
        "estoque.view",
    ],
    "STOREKEEPER": [
        "os.view",
        "cadastros.view",
        "compras.view", "compras.create",
        "estoque.view", "estoque.move",
    ],
}
