from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.contrib import messages
from django.http import Http404
from django.views.decorators.http import require_POST
from core.seo import DEMO_PREFIX, breadcrumbs, product_schema
from core.utils import MAX_ID, decimal_param, int_param
from .models import Category, Product, Cart, CartItem


def marketplace_home(request):
    query = request.GET.get("q", "")
    category_slug = request.GET.get("cat", "")

    products = Product.objects.filter(is_active=True)
    if query:
        products = products.filter(
            Q(name__icontains=query) | Q(description__icontains=query)
        )
    if category_slug:
        products = products.filter(category__slug=category_slug)

    categories = Category.objects.all()
    cart_count = 0
    if request.user.is_authenticated:
        cart, _ = Cart.objects.get_or_create(user=request.user)
        cart_count = cart.count()

    return render(
        request,
        "marketplace/marketplace.html",
        {
            "products": products,
            "categories": categories,
            "query": query,
            "active_category": category_slug,
            "cart_count": cart_count,
        },
    )


def product_detail(request, pk):
    product = get_object_or_404(Product, pk=pk)
    if not product.is_active and product.seller != request.user:
        raise Http404
    cart_count = 0
    if request.user.is_authenticated:
        cart, _ = Cart.objects.get_or_create(user=request.user)
        cart_count = cart.count()
    context = {"product": product, "cart_count": cart_count}
    if product.is_active and not product.seller.username.startswith(DEMO_PREFIX):
        context["schema"] = product_schema(request, product) + breadcrumbs(
            request, ("Marktplatz", reverse("marketplace_home")), (product.name, request.path))
    else:
        context["indexable"] = False
    return render(request, "marketplace/product_detail.html", context)


@login_required
def product_create(request):
    categories = Category.objects.all()
    if request.method == "POST":
        price = decimal_param(request.POST.get("price"))
        name = request.POST.get("name", "").strip()[:500]
        image_url = request.POST.get("image_url", "").strip()
        error = ""
        if not name:
            error = "Bitte gib einen Produktnamen ein."
        elif price is None or not 0 <= price < 100000000:
            error = "Bitte gib einen gültigen Preis ein."
        elif image_url and (not image_url.startswith("https://") or len(image_url) > 200):
            error = "Die Bild-Adresse muss mit https:// beginnen und darf höchstens 200 Zeichen haben."
        if error:
            return render(request, "marketplace/product_form.html", {
                "categories": categories, "error": error, "form": request.POST,
            })
        category = Category.objects.filter(id=int_param(request.POST.get("category"), 0, 1, MAX_ID)).first()
        Product.objects.create(
            seller=request.user,
            category=category,
            name=name,
            description=request.POST.get("description", ""),
            price=price,
            image_url=image_url,
        )
        messages.success(request, f"„{name}“ ist jetzt im Marktplatz.")
        return redirect("marketplace_home")
    return render(request, "marketplace/product_form.html", {"categories": categories})


@login_required
def cart_view(request):
    cart, _ = Cart.objects.get_or_create(user=request.user)
    return render(request, "marketplace/cart.html", {"cart": cart})


@login_required
@require_POST
def product_remove(request, pk):
    product = get_object_or_404(Product, pk=pk, seller=request.user)
    product.is_active = False
    product.save(update_fields=["is_active"])
    messages.success(request, f"„{product.name}“ ist nicht mehr im Marktplatz.")
    return redirect("marketplace_home")


@login_required
@require_POST
def cart_add(request, product_id):
    product = get_object_or_404(Product, pk=product_id, is_active=True)
    cart, _ = Cart.objects.get_or_create(user=request.user)
    item, created = CartItem.objects.get_or_create(cart=cart, product=product)
    if not created:
        item.quantity += 1
        item.save()
    messages.success(request, f'„{product.name}“ zum Warenkorb hinzugefügt.')
    return redirect("cart_view")


@login_required
def cart_update(request, item_id):
    item = get_object_or_404(CartItem, pk=item_id, cart__user=request.user)
    if request.method == "POST":
        qty = int_param(request.POST.get("quantity"), 1, 0, 99)
        if qty > 0:
            item.quantity = qty
            item.save()
        else:
            item.delete()
    return redirect("cart_view")


@login_required
@require_POST
def cart_remove(request, item_id):
    item = get_object_or_404(CartItem, pk=item_id, cart__user=request.user)
    item.delete()
    return redirect("cart_view")
