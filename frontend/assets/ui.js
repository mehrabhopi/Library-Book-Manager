(function () {
    'use strict';

    const app = angular.module('libraryApp');

    app.directive('actionDialog', ['$timeout', function ($timeout) {
        return {
            link: function (scope, element, attributes) {
                const dialog = element[0];
                const document = dialog.ownerDocument;
                let trigger;

                function handleCancel(event) {
                    event.preventDefault();
                    scope.$evalAsync(attributes.onDialogCancel);
                }

                dialog.addEventListener('cancel', handleCancel);
                scope.$watch(attributes.actionDialog, function (state) {
                    if (state && !dialog.open) {
                        trigger = document.activeElement;
                        dialog.showModal();
                        $timeout(() => dialog.querySelector('[data-dialog-focus]')?.focus(), 0, false);
                    } else if (!state && dialog.open) {
                        dialog.close();
                        if (trigger?.isConnected) {
                            trigger.focus();
                        }
                    }
                });

                scope.$on('$destroy', function () {
                    dialog.removeEventListener('cancel', handleCancel);
                    if (dialog.open) {
                        dialog.close();
                    }
                });
            }
        };
    }]);

    app.directive('focusTarget', [function () {
        return {
            link: function (scope, element, attributes) {
                function focus(event) {
                    event.preventDefault();
                    element[0].ownerDocument.getElementById(attributes.focusTarget)?.focus();
                }

                element.on('click', focus);
                scope.$on('$destroy', () => element.off('click', focus));
            }
        };
    }]);

    app.directive('focusRenderedView', ['$timeout', function ($timeout) {
        return {
            link: function (scope, element) {
                let rendered = false;

                scope.$on('$viewContentLoaded', function () {
                    if (rendered) {
                        $timeout(() => element[0].focus(), 0, false);
                    }
                    rendered = true;
                });
            }
        };
    }]);

    app.filter('calendarDate', ['$filter', function ($filter) {
        const format = $filter('date');
        return (value) => value ? format(value + 'T00:00:00', 'MMM d, y') : '—';
    }]);
}());
