document.addEventListener("DOMContentLoaded", function () {

    const deliveryMode = document.getElementById("deliveryMode");
    const deliveryAreaSection = document.getElementById("deliveryAreaSection");

    if (!deliveryMode || !deliveryAreaSection) {
        console.log("Delivery mode elements not found");
        return;
    }

    function updateDeliveryUI() {
        const mode = deliveryMode.value;

        if (mode === "SELF") {
            deliveryAreaSection.style.display = "none";
        }

        else if (mode === "INSIDE_CITY") {
            deliveryAreaSection.style.display = "block";
        }

        else if (mode === "PATHAO") {
            deliveryAreaSection.style.display = "block";
        }
    }

    // Run once on page load
    updateDeliveryUI();

    // Listen for changes
    deliveryMode.addEventListener("change", updateDeliveryUI);
});
