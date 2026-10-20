import Alpine from "alpinejs";
import "htmx.org";

import {
  fiatStore,
  hydrateFiatStore,
  syncFiatStore,
  type FiatStoreContext,
} from "../../store/fiat-store";

window.Alpine = Alpine;

document.addEventListener("alpine:init", () => {
  Alpine.data("fiatConfig", () => ({
    state: fiatStore.getSnapshot().context as FiatStoreContext,
    mainFiatSelection: fiatStore.getSnapshot().context.mainFiat?.id ?? null,
    unsubscribe: null as { unsubscribe: () => void } | null,

    init() {
      hydrateFiatStore();
      this.state = fiatStore.getSnapshot().context;
      this.mainFiatSelection = this.state.mainFiat?.id ?? null;
      this.unsubscribe = fiatStore.subscribe((snapshot) => {
        this.state = snapshot.context;
        this.mainFiatSelection = this.state.mainFiat?.id ?? null;
        this.$nextTick(() => (window as any).htmx?.process(this.$root));
        this.$nextTick(() => (window as any).lucide?.createIcons());
      });
      document.addEventListener("fiat-sync", this.syncAfterMutation);
      syncFiatStore();
      this.$nextTick(() => (window as any).htmx?.process(this.$root));
      (window as any).lucide?.createIcons();
    },

    syncAfterMutation() {
      syncFiatStore();
    },

    secondaryFiats() {
      const mainId = this.state.mainFiat?.id;
      return mainId ? this.state.fiats.filter((fiat) => fiat.id !== mainId) : [];
    },

    directRateFor(valueTo: number) {
      return this.state.directComparisons.find(
        (comparison) => comparison.value_to === valueTo,
      );
    },

    destroy() {
      this.unsubscribe?.unsubscribe();
      document.removeEventListener("fiat-sync", this.syncAfterMutation);
    },
  }));
});

Alpine.start();
