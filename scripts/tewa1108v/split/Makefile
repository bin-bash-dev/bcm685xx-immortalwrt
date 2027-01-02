include $(TOPDIR)/rules.mk

PKG_NAME:=tewa1108v-center
PKG_VERSION:=4.0
PKG_RELEASE:=1
PKGARCH:=all

include $(INCLUDE_DIR)/package.mk

define Package/tewa1108v-center
  SECTION:=net
  CATEGORY:=Network
  TITLE:=TEWA-1108V split traffic center and diagnostics
  DEPENDS:=@TARGET_bcmbca +curl +ca-bundle +ip-full +flock +jsonfilter +rpcd +luci-base +kmod-nft-tproxy +kmod-nft-socket
endef

define Package/tewa1108v-center/conffiles
/etc/config/tewa_acl
/etc/config/tewa_center
endef

define Build/Prepare
	mkdir -p $(PKG_BUILD_DIR)
endef

define Build/Compile
endef

define Package/tewa1108v-center/install
	$(INSTALL_DIR) $(1)
	sh "$(CURDIR)/install.sh" --stage "$(1)"
endef

$(eval $(call BuildPackage,tewa1108v-center))
