"""
This module defines the `SchedulerRegistry`, a static class used to register
and manage callback functions that are intended to be scheduled for periodic
execution (hourly, minutely) by a scheduler service.

The registry provides static methods to add and list these callbacks,
which are stored in static lists categorized by their intended frequency.
This allows different parts of the application to register functions to be run
by a central scheduler without needing direct access to the scheduler instance itself.
"""

from collections.abc import Callable, Iterable  # For type hinting callables and iterables

from marvin.core import root_logger  # Application logger

# Logger instance for this module
logger = root_logger.get_logger()


class SchedulerRegistry:
    """
    A static container class for registering and managing callback functions
    intended for scheduled execution.

    This class uses static lists (`_hourly`, `_minutely`) to store
    references to functions that should be run at different frequencies.
    All methods are static, allowing for global registration and management of
    these scheduled tasks throughout the application.

    The actual scheduling and execution of these registered callbacks are handled
    by a separate scheduler service that would consume these lists.
    """

    _hourly: list[Callable[[], None]] = []  # Callbacks to be run hourly.
    _minutely: list[Callable[[], None]] = []  # Callbacks to be run every minute.

    @staticmethod
    def _register(
        frequency_name: str,  # Renamed `name` to `frequency_name` for clarity
        callback_list: list[Callable[[], None]],  # Renamed `callbacks` to `callback_list`
        new_callbacks: Iterable[Callable[[], None]],  # Renamed `callback` to `new_callbacks`
    ) -> None:
        """
        Internal static helper method to register one or more callbacks to a specific list.

        Args:
            frequency_name (str): The name of the frequency category (e.g., "hourly", "minutely")
                                  for logging purposes.
            callback_list (list[Callable[[], None]]): The specific static list
                                                     (e.g., `SchedulerRegistry._hourly`)
                                                     to which the callbacks will be added.
            new_callbacks (Iterable[Callable[[], None]]): An iterable of callback functions
                                                          to register.
        """
        for cb_func in new_callbacks:  # Renamed `cb` to `cb_func`
            logger.debug(f"Registering {frequency_name} callback: {getattr(cb_func, '__name__', repr(cb_func))}")
            callback_list.append(cb_func)

    @staticmethod
    def register_hourly(*callbacks_to_add: Callable[[], None]) -> None:  # Renamed
        """
        Registers one or more callback functions to be scheduled for hourly execution.

        Args:
            *callbacks_to_add (Callable[[], None]): Variable number of callback functions.
        """
        SchedulerRegistry._register("hourly", SchedulerRegistry._hourly, callbacks_to_add)

    @staticmethod
    def register_minutely(*callbacks_to_add: Callable[[], None]) -> None:  # Renamed
        """
        Registers one or more callback functions to be scheduled for minutely execution.

        Args:
            *callbacks_to_add (Callable[[], None]): Variable number of callback functions.
        """
        SchedulerRegistry._register("minutely", SchedulerRegistry._minutely, callbacks_to_add)

    @staticmethod
    def print_jobs() -> None:
        """
        Prints all registered scheduled jobs (callbacks) to the debug log.

        This method iterates through the hourly and minutely callback lists
        and logs the name of each registered function. Useful for debugging and
        verifying which tasks are currently registered with the scheduler system.
        """
        logger.debug("--- Registered Hourly Jobs ---")
        if SchedulerRegistry._hourly:
            for job_func in SchedulerRegistry._hourly:
                logger.debug(f"Hourly job: {getattr(job_func, '__name__', repr(job_func))}")
        else:
            logger.debug("No hourly jobs registered.")

        logger.debug("--- Registered Minutely Jobs ---")
        if SchedulerRegistry._minutely:
            for job_func in SchedulerRegistry._minutely:
                logger.debug(f"Minutely job: {getattr(job_func, '__name__', repr(job_func))}")
        else:
            logger.debug("No minutely jobs registered.")
        logger.debug("--- End of Registered Jobs ---")
